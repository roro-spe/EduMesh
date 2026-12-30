# backend/db/migrations.py
from sqlalchemy import text
from backend.dependencies import AsyncSessionLocal
from backend.core.logger import get_logger

logger = get_logger(__name__)

# 所有补丁，按时间顺序追加。SQL 必须幂等（带 IF NOT EXISTS）
_MIGRATIONS: list[tuple[str, str]] = [
    (
        "learning closed loop",
        """CREATE TABLE IF NOT EXISTS learning_progress (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            course_id VARCHAR(64) NOT NULL,
            chapter_id VARCHAR(128) NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'not_started',
            started_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (tenant_id, student_id, course_id, chapter_id)
        );
        CREATE TABLE IF NOT EXISTS learning_plans (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title VARCHAR(200) NOT NULL,
            source VARCHAR(64) NOT NULL DEFAULT 'manual',
            starts_on DATE NOT NULL,
            ends_on DATE NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'active',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS learning_tasks (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            plan_id UUID REFERENCES learning_plans(id) ON DELETE SET NULL,
            course_id VARCHAR(64), chapter_id VARCHAR(128), title VARCHAR(200) NOT NULL,
            source_type VARCHAR(32) NOT NULL DEFAULT 'manual', source_id VARCHAR(128),
            knowledge_tag VARCHAR(128), status VARCHAR(16) NOT NULL DEFAULT 'pending',
            due_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), completed_at TIMESTAMPTZ,
            UNIQUE (tenant_id, student_id, source_type, source_id)
        );
        CREATE TABLE IF NOT EXISTS learning_retests (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            task_id UUID REFERENCES learning_tasks(id) ON DELETE SET NULL,
            original_submission_id VARCHAR(128), knowledge_tag VARCHAR(128),
            status VARCHAR(16) NOT NULL DEFAULT 'pending', questions JSONB NOT NULL DEFAULT '[]',
            result JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), completed_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS idx_learning_tasks_student ON learning_tasks(tenant_id, student_id, status);
        CREATE INDEX IF NOT EXISTS idx_learning_progress_student ON learning_progress(tenant_id, student_id, course_id);
        """,
    ),
    (
        "assistant action drafts",
        """CREATE TABLE IF NOT EXISTS assistant_action_drafts (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            action_type VARCHAR(64) NOT NULL,
            payload JSONB NOT NULL,
            source JSONB NOT NULL DEFAULT '{}',
            status VARCHAR(16) NOT NULL DEFAULT 'draft',
            result JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            confirmed_at TIMESTAMPTZ,
            UNIQUE (tenant_id, student_id, id)
        );
        CREATE INDEX IF NOT EXISTS idx_assistant_drafts_student ON assistant_action_drafts(tenant_id, student_id, created_at DESC);""",
    ),
    (
        "resume versions",
        """ALTER TABLE resume_reviews ADD COLUMN IF NOT EXISTS version_id UUID;
        ALTER TABLE interview_sessions ADD COLUMN IF NOT EXISTS resume_version_id UUID;
        CREATE TABLE IF NOT EXISTS resume_versions (
            id UUID PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            version_no INTEGER NOT NULL, name VARCHAR(200) NOT NULL,
            content TEXT NOT NULL DEFAULT '', source VARCHAR(64) NOT NULL DEFAULT 'upload',
            source_review_id UUID, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (tenant_id, student_id, version_no)
        );
        CREATE INDEX IF NOT EXISTS idx_resume_versions_student ON resume_versions(tenant_id, student_id, created_at DESC);""",
    ),
    (
        "exam authoring",
        """ALTER TABLE exams
            ADD COLUMN IF NOT EXISTS catalog_visible BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS authoring_draft JSONB,
            ADD COLUMN IF NOT EXISTS paper_pdf BYTEA,
            ADD COLUMN IF NOT EXISTS paper_filename VARCHAR(180),
            ADD COLUMN IF NOT EXISTS assistant_turn_id BIGINT,
            ADD COLUMN IF NOT EXISTS revision INTEGER NOT NULL DEFAULT 0""",
    ),
    (
        "unique assistant exam draft",
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_exams_assistant_draft
           ON exams (tenant_id, created_by, assistant_turn_id)
           WHERE assistant_turn_id IS NOT NULL""",
    ),
    (
        "exam_submissions.recovery",
        """ALTER TABLE exam_submissions
            ADD COLUMN IF NOT EXISTS work_docx BYTEA,
            ADD COLUMN IF NOT EXISTS work_state JSONB,
            ADD COLUMN IF NOT EXISTS work_stage TEXT""",
    ),
    (
        "resume_reviews.recovery",
        """ALTER TABLE resume_reviews
            ADD COLUMN IF NOT EXISTS work_pdf BYTEA,
            ADD COLUMN IF NOT EXISTS work_state JSONB,
            ADD COLUMN IF NOT EXISTS work_stage TEXT""",
    ),
    (
        "knowledge_document_versions",
        """CREATE TABLE IF NOT EXISTS knowledge_document_versions (
            tenant_id VARCHAR(64) NOT NULL,
            course_id VARCHAR(64) NOT NULL,
            document_id VARCHAR(64) NOT NULL,
            active_storage_id VARCHAR(64) NOT NULL,
            PRIMARY KEY (tenant_id, course_id, document_id)
        )""",
    ),
    (
        "exam_submissions.weak_points",
        "ALTER TABLE exam_submissions ADD COLUMN IF NOT EXISTS weak_points JSONB",
    ),
    (
        "exam_reviews.knowledge_tag",
        "ALTER TABLE exam_reviews ADD COLUMN IF NOT EXISTS knowledge_tag VARCHAR(128)",
    ),
    (
        "idx_exam_submissions_student_created",
        "CREATE INDEX IF NOT EXISTS idx_exam_submissions_student_created "
        "ON exam_submissions (student_id, created_at DESC)",
    ),
    ("qa_sessions.course_id", "ALTER TABLE qa_sessions ADD COLUMN IF NOT EXISTS course_id VARCHAR(64)"),
    (
        "interview_sessions.turn_state",
        "ALTER TABLE interview_sessions ADD COLUMN IF NOT EXISTS turn_state JSONB",
    ),
    (
        "exam_submissions.pending_review_data",
        "ALTER TABLE exam_submissions ADD COLUMN IF NOT EXISTS pending_review_data JSONB",
    ),
    (
        "unified_chat_turns",
        """CREATE TABLE IF NOT EXISTS unified_chat_turns (
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            tenant_id VARCHAR(64) NOT NULL,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            session_id VARCHAR(128) NOT NULL,
            question TEXT NOT NULL,
            answer JSONB NOT NULL,
            PRIMARY KEY (tenant_id, user_id, session_id, id)
        )""",
    ),
    (
        "qa_chat_turns",
        """CREATE TABLE IF NOT EXISTS qa_chat_turns (
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            tenant_id VARCHAR(64) NOT NULL,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            session_id TEXT NOT NULL,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, user_id, session_id, id)
        )""",
    ),
    (
        "qa_chat_turns.meta",
        "ALTER TABLE qa_chat_turns ADD COLUMN IF NOT EXISTS meta JSONB NOT NULL DEFAULT '{}'",
    ),
    (
        "chat_request_receipts",
        """CREATE TABLE IF NOT EXISTS chat_request_receipts (
            scope VARCHAR(16) NOT NULL,
            tenant_id VARCHAR(64) NOT NULL,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            session_id TEXT NOT NULL,
            request_id UUID NOT NULL,
            payload JSONB NOT NULL,
            events JSONB NOT NULL,
            PRIMARY KEY (scope, tenant_id, user_id, session_id, request_id)
        )""",
    ),
    (
        "exam_reviews.fractional_scores",
        """DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_attribute
                WHERE attrelid = 'exam_reviews'::regclass
                  AND attname IN ('teacher_score', 'final_score')
                  AND atttypid = 'integer'::regtype
            ) THEN
                ALTER TABLE exam_reviews
                    ALTER COLUMN teacher_score TYPE NUMERIC,
                    ALTER COLUMN final_score TYPE NUMERIC;

                -- 仅恢复原始批改 JSON 能证实被整数列截断的教师改分。
                WITH recorded_scores AS (
                    SELECT id, CASE
                        WHEN jsonb_typeof(ai_raw_result->'teacher_score') = 'number'
                         AND ai_raw_result->'teacher_score' = ai_raw_result->'final_score'
                        THEN (ai_raw_result->>'teacher_score')::numeric
                    END AS score
                    FROM exam_reviews
                )
                UPDATE exam_reviews AS review
                SET teacher_score = recorded.score, final_score = recorded.score
                FROM recorded_scores AS recorded
                WHERE review.id = recorded.id
                  AND review.teacher_score = trunc(recorded.score)
                  AND review.final_score = trunc(recorded.score)
                  AND recorded.score <> trunc(recorded.score);
            END IF;
        END $$""",
    ),
    ("learning_tasks.position", "ALTER TABLE learning_tasks ADD COLUMN IF NOT EXISTS position INTEGER"),
    (
        "learning task source knowledge uniqueness",
        "ALTER TABLE learning_tasks DROP CONSTRAINT IF EXISTS learning_tasks_tenant_id_student_id_source_type_source_id_key",
    ),
    (
        "learning task source knowledge unique index",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_learning_task_source_knowledge ON learning_tasks "
        "(tenant_id, student_id, source_type, source_id, COALESCE(knowledge_tag, '')) WHERE source_id IS NOT NULL",
    ),
    (
        "learning retest drafts",
        """CREATE TABLE IF NOT EXISTS learning_retest_drafts (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            task_id UUID NOT NULL REFERENCES learning_tasks(id) ON DELETE CASCADE,
            original_submission_id VARCHAR(128) NOT NULL,
            knowledge_tag VARCHAR(128) NOT NULL,
            questions JSONB NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'draft',
            retest_id UUID REFERENCES learning_retests(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            confirmed_at TIMESTAMPTZ
        )""",
    ),
    ("idx_learning_retest_drafts_owner", "CREATE INDEX IF NOT EXISTS idx_learning_retest_drafts_owner ON learning_retest_drafts(tenant_id, student_id, created_at DESC)"),
    ("idx_learning_tasks_plan_position", "CREATE INDEX IF NOT EXISTS idx_learning_tasks_plan_position ON learning_tasks(tenant_id, student_id, plan_id, position)"),
    (
        "resume_versions learning loop links",
        "ALTER TABLE resume_versions ADD COLUMN IF NOT EXISTS parent_version_id UUID REFERENCES resume_versions(id), "
        "ADD COLUMN IF NOT EXISTS source_interview_session_id UUID REFERENCES interview_sessions(id)",
    ),
    (
        "teaching classes",
        """CREATE TABLE IF NOT EXISTS teaching_classes (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            teacher_id UUID NOT NULL REFERENCES users(id),
            course_id VARCHAR(64) NOT NULL,
            name VARCHAR(120) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""",
    ),
    (
        "teaching class members",
        """CREATE TABLE IF NOT EXISTS teaching_class_members (
            class_id UUID NOT NULL REFERENCES teaching_classes(id),
            student_id UUID NOT NULL REFERENCES users(id),
            joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (class_id, student_id)
        )""",
    ),
    (
        "teaching exam assignments",
        """CREATE TABLE IF NOT EXISTS teaching_exam_assignments (
            exam_id UUID PRIMARY KEY REFERENCES exams(id),
            class_id UUID NOT NULL REFERENCES teaching_classes(id),
            published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""",
    ),
    (
        "teaching exam roster",
        """CREATE TABLE IF NOT EXISTS teaching_exam_members (
            exam_id UUID NOT NULL REFERENCES teaching_exam_assignments(exam_id),
            student_id UUID NOT NULL REFERENCES users(id),
            PRIMARY KEY (exam_id, student_id)
        )""",
    ),
    (
        "teaching exam assignment course",
        "ALTER TABLE teaching_exam_assignments ADD COLUMN IF NOT EXISTS course_id VARCHAR(64); "
        "CREATE INDEX IF NOT EXISTS idx_teaching_exam_assignments_course ON teaching_exam_assignments(course_id)",
    ),
    (
        "teaching class teacher index",
        "CREATE INDEX IF NOT EXISTS idx_teaching_classes_teacher ON teaching_classes(tenant_id, teacher_id, created_at)",
    ),
    (
        "teaching assignment class index",
        "CREATE INDEX IF NOT EXISTS idx_teaching_exam_assignments_class ON teaching_exam_assignments(class_id, published_at)",
    ),
    (
        "teacher course drafts and published snapshots",
        """CREATE TABLE IF NOT EXISTS teaching_courses (
            id VARCHAR(64) PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            teacher_id UUID NOT NULL REFERENCES users(id),
            draft JSONB NOT NULL,
            published JSONB,
            revision INTEGER NOT NULL DEFAULT 0,
            published_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_teaching_courses_owner
            ON teaching_courses(tenant_id, teacher_id, updated_at)""",
    ),
    (
        "published course classrooms",
        """CREATE TABLE IF NOT EXISTS teaching_course_classes (
            course_id VARCHAR(64) NOT NULL REFERENCES teaching_courses(id),
            class_id UUID NOT NULL REFERENCES teaching_classes(id),
            PRIMARY KEY (course_id, class_id)
        );
        CREATE INDEX IF NOT EXISTS idx_teaching_course_classes_class
            ON teaching_course_classes(class_id)""",
    ),
    (
        "class course selections",
        """CREATE TABLE IF NOT EXISTS teaching_class_courses (
            class_id UUID NOT NULL REFERENCES teaching_classes(id),
            course_id VARCHAR(64) NOT NULL,
            is_managed BOOLEAN NOT NULL DEFAULT FALSE,
            PRIMARY KEY (class_id, course_id)
        );
        CREATE INDEX IF NOT EXISTS idx_teaching_class_courses_class
            ON teaching_class_courses(class_id, course_id);
        INSERT INTO teaching_class_courses(class_id, course_id, is_managed)
            SELECT id, course_id, course_id LIKE 'tc-%' FROM teaching_classes
            WHERE course_id IS NOT NULL ON CONFLICT DO NOTHING""",
    ),
    (
        "student profiles",
        """CREATE TABLE IF NOT EXISTS student_profiles (
            tenant_id VARCHAR(64) NOT NULL,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            nickname VARCHAR(30),
            school VARCHAR(100),
            education VARCHAR(8) CHECK (education IN ('初中', '高中', '中专', '专科', '本科', '硕士', '博士', '其他')),
            major VARCHAR(100),
            enrollment_year SMALLINT CHECK (enrollment_year BETWEEN 1900 AND 2100),
            graduation_year SMALLINT CHECK (graduation_year BETWEEN 1900 AND 2100),
            interests VARCHAR(200),
            learning_goals VARCHAR(500),
            target_position VARCHAR(100),
            CHECK (enrollment_year <= graduation_year),
            PRIMARY KEY (tenant_id, student_id)
        )""",
    ),
    (
        "exam due date column",
        "ALTER TABLE exams ADD COLUMN IF NOT EXISTS due_date TIMESTAMPTZ",
    ),
    (
        "tenants",
        """CREATE TABLE IF NOT EXISTS tenants (
            id VARCHAR(64) PRIMARY KEY,
            slug VARCHAR(64) UNIQUE NOT NULL,
            name VARCHAR(120) NOT NULL,
            plan VARCHAR(32) NOT NULL DEFAULT 'pro',
            settings JSONB NOT NULL DEFAULT '{}',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        INSERT INTO tenants (id, slug, name, plan)
        VALUES ('tenant_default', 'default', '启航技术学院', 'pro')
        ON CONFLICT (id) DO NOTHING;
        CREATE INDEX IF NOT EXISTS idx_tenants_slug ON tenants(slug)""",
    ),
    (
        "tenant ai usage analytics",
        """CREATE TABLE IF NOT EXISTS tenant_ai_usage (
            id UUID PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            agent_type VARCHAR(32) NOT NULL,
            model_id VARCHAR(64) NOT NULL,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER NOT NULL DEFAULT 0,
            fallback_used BOOLEAN NOT NULL DEFAULT FALSE,
            status VARCHAR(16) NOT NULL DEFAULT 'ok',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_tenant_ai_usage_tenant_created
            ON tenant_ai_usage (tenant_id, created_at DESC)""",
    ),
]


async def run_migrations() -> None:
    """执行幂等的 Schema 补丁，将失败传递给启动和就绪检查。"""
    for desc, sql in _MIGRATIONS:
        try:
            async with AsyncSessionLocal.begin() as session:
                # asyncpg prepares one statement at a time. Newer idempotent
                # patches may contain several plain DDL statements, so split
                # those statements while preserving existing DO $$ blocks.
                statements = [sql]
                if ";" in sql and "DO $$" not in sql:
                    statements = [part.strip() for part in sql.split(";") if part.strip()]
                for statement in statements:
                    await session.execute(text(statement))
        except Exception as exc:
            raise RuntimeError(f"Schema migration failed: {desc}") from exc
    logger.info("db.migrations_done", count=len(_MIGRATIONS))
