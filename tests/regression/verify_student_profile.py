"""Exercise real student profile routes against the isolated closed-loop database."""

import asyncio
import json
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import text

from tests.regression.closed_loop_fixture import check_database, configure
from tests.regression.verify_stage1 import block_http


PROFILE = "/api/v1/student/profile"
AUTH = "/api/v1/auth"
EMPTY = dict.fromkeys((
    "nickname", "school", "education", "major", "enrollment_year", "graduation_year",
    "interests", "learning_goals", "target_position",
))


async def run():
    configure()
    from backend.api.router import api_router
    from backend.api.v1.auth import _create_access_token, pwd_context
    from backend.db.migrations import run_migrations
    from backend.dependencies import AsyncSessionLocal, engine

    await check_database(engine)
    prefix, password = uuid4().hex[:12], uuid4().hex
    password_hash = pwd_context.hash(password)
    actors = {
        name: {"id": str(uuid4()), "tenant": f"{prefix}-{tenant}", "username": f"{prefix}-{name}", "role": role}
        for name, tenant, role in (
            ("owner", "local", "student"), ("peer", "local", "student"),
            ("outside", "foreign", "student"), ("teacher", "local", "teacher"),
        )
    }

    try:
        await run_migrations()
        await run_migrations()
        print("PASS migration repeated")
        async with AsyncSessionLocal.begin() as db:
            for actor in actors.values():
                await db.execute(text("""
                    INSERT INTO users(id, tenant_id, username, email, password_hash, role)
                    VALUES (:id, :tenant, :username, :email, :password_hash, :role)
                """), {**actor, "email": f"{actor['username']}@example.test", "password_hash": password_hash})

        app = FastAPI()
        app.include_router(api_router, prefix="/api/v1")
        transport = httpx.ASGITransport(app=app)
        with patch.object(httpx.HTTPTransport, "handle_request", block_http), patch.object(
            httpx.AsyncHTTPTransport, "handle_async_request", block_http
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                async def login(name):
                    response = await client.post(f"{AUTH}/login", json={
                        "username": actors[name]["username"], "password": password,
                    })
                    assert response.status_code == 200, response.status_code
                    return {"Authorization": f"Bearer {response.json()['access_token']}"}

                async def request(method, *, headers=None, status=200, **kwargs):
                    response = await client.request(method, PROFILE, headers=headers, **kwargs)
                    assert response.status_code == status, (method, status, response.status_code)
                    assert response.headers["Cache-Control"] == "no-store"
                    return response

                owner, peer, outside, teacher = await asyncio.gather(*(login(name) for name in actors))
                assert (await request("GET", headers=owner)).json() == EMPTY
                assert (await request("PATCH", headers=owner, json={})).json() == EMPTY
                saved = {
                    "nickname": "测试昵称", "school": "示例学校", "education": "本科", "major": "软件工程",
                    "enrollment_year": 2022, "graduation_year": 2026, "interests": "数据库",
                    "learning_goals": "完成课程项目", "target_position": "开发工程师",
                }
                result = await request("PATCH", headers=owner, json={**saved, "nickname": "\u3000测试昵称 "})
                assert result.json() == saved
                assert (await request("GET", headers=await login("owner"))).json() == saved
                account = (await client.get(f"{AUTH}/me", headers=owner)).json()
                assert account["user_id"] == actors["owner"]["id"] and not EMPTY.keys() & account.keys()
                print("PASS read, empty update, normalization, save, relogin, account isolation")

                for headers in (peer, outside):
                    assert (await request("GET", headers=headers)).json() == EMPTY
                    await request("PATCH", headers=headers, json={"nickname": "另一账号昵称"})
                assert (await request("GET", headers=owner)).json() == saved
                wrong_tenant = _create_access_token({
                    "sub": actors["owner"]["id"], "tenant_id": actors["outside"]["tenant"], "role": "student",
                }, 1)
                for headers, status in (
                    (None, 403), (teacher, 403), ({"Authorization": "Bearer invalid"}, 401),
                    ({"Authorization": f"Bearer {wrong_tenant}"}, 403),
                ):
                    await request("GET", headers=headers, status=status)
                    await request("PATCH", headers=headers, status=status, json={"nickname": "越权"})
                print("PASS anonymous, invalid token, teacher, peer and cross-tenant access checks")

                marker = "private-validation-marker"
                for invalid in (
                    {marker: marker}, {"student_id": actors["peer"]["id"]},
                    {"nickname": marker * 2}, {"nickname": {marker: marker}},
                    {"school": "x" * 101}, {"major": "x" * 101}, {"interests": "x" * 201},
                    {"learning_goals": "x" * 501}, {"target_position": "x" * 101},
                    {"education": marker}, {"enrollment_year": "2022"}, {"enrollment_year": 2022.0},
                    {"graduation_year": True}, {"enrollment_year": 1899}, {"graduation_year": 2101},
                    {"enrollment_year": 2027, "nickname": marker},
                    {"nickname": marker + "\0"}, {"nickname": marker + "\ud800"},
                    [marker], None,
                ):
                    response = await request("PATCH", headers={**owner, "Content-Type": "application/json"},
                                             status=422, content=json.dumps(invalid))
                    assert marker not in response.text
                    assert all(set(error) == {"loc", "msg"} for error in response.json()["detail"])
                malformed = await request("PATCH", headers={**owner, "Content-Type": "application/json"},
                                          status=422, content=f'{{"nickname": "{marker}')
                assert marker not in malformed.text
                assert (await request("GET", headers=owner)).json() == saved
                updated = await request("PATCH", headers=owner, json={"nickname": None, "school": " \t"})
                assert updated.json() == {**saved, "nickname": None, "school": None}
                assert (await request("PATCH", headers=owner, json=EMPTY)).json() == EMPTY
                assert (await request("GET", headers=await login("owner"))).json() == EMPTY
                print("PASS validation, sanitized errors, merged year validation, patch and clearing")

                # The owner has an existing profile. The peer will exercise concurrent first writes.
                async with AsyncSessionLocal.begin() as db:
                    await db.execute(text("DELETE FROM student_profiles WHERE student_id = :id"), actors["peer"])
                await asyncio.gather(
                    request("PATCH", headers=peer, json={"major": "软件工程"}),
                    request("PATCH", headers=peer, json={"school": "示例学校"}),
                )
                assert (await request("GET", headers=peer)).json() == {**EMPTY, "major": "软件工程", "school": "示例学校"}
                results = await asyncio.gather(*(
                    client.patch(PROFILE, headers=owner, json={key: value})
                    for key, value in (("enrollment_year", 2026), ("graduation_year", 2022))
                ))
                assert sorted(response.status_code for response in results) == [200, 422]
                assert (await request("GET", headers=owner)).json() in (
                    {**EMPTY, "enrollment_year": 2026}, {**EMPTY, "graduation_year": 2022},
                )
                async with AsyncSessionLocal.begin() as db:
                    await db.execute(text("UPDATE users SET is_active = FALSE WHERE id = :id"), actors["owner"])
                await request("GET", headers=owner, status=403)
                await request("PATCH", headers=owner, status=403, json={"nickname": "越权"})
                print("PASS concurrent writes, cross-field consistency and disabled account")
    finally:
        async with AsyncSessionLocal.begin() as db:
            for actor in actors.values():
                await db.execute(text("DELETE FROM users WHERE id = :id AND tenant_id = :tenant"), actor)
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())
