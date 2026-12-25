"""Submission workspaces, Skill 1.1 outputs and private follow-ups."""

from alembic import op
from sqlalchemy import inspect

revision = "002"
down_revision = "001"


def upgrade():
    for table, columns in {
        "users": {
            "display_name": "VARCHAR(128)",
            "real_name": "VARCHAR(128)",
            "deleted_at": "BIGINT",
            "contact": "VARCHAR(180)",
        },
        "jobs": {"parent_job": "CHAR(32)", "question": "TEXT", "asked_by": "CHAR(32)"},
        "domains": {"invite_until": "BIGINT"},
    }.items():
        known = {x["name"] for x in inspect(op.get_bind()).get_columns(table)}
        for name, typ in columns.items():
            if name not in known:
                op.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
    for stmt in """
    preferences(domain CHAR(32),target CHAR(32),model CHAR(32),skill CHAR(32),temporary BOOLEAN,PRIMARY KEY(domain,target),FOREIGN KEY(domain,model) REFERENCES profiles(domain,id),FOREIGN KEY(domain,skill) REFERENCES profiles(domain,id));
    read_marks(actor CHAR(32),submission CHAR(32),at_ms BIGINT, PRIMARY KEY(actor,submission));
    internal_notes(id CHAR(32) PRIMARY KEY,submission CHAR(32),actor CHAR(32),body TEXT,created BIGINT, FOREIGN KEY(submission) REFERENCES submissions(id));
    annotations(id CHAR(32) PRIMARY KEY, job CHAR(32), actor CHAR(32),file_id CHAR(32),page INT,rect JSON,body TEXT,created BIGINT,FOREIGN KEY(job) REFERENCES jobs(id),FOREIGN KEY(file_id) REFERENCES attachments(id));
    paper_metadata(id CHAR(32) PRIMARY KEY,job CHAR(32),version_id CHAR(32),domain CHAR(32),attachment CHAR(32),revision INT,title TEXT,abstract_text MEDIUMTEXT,raw_json JSON,actor CHAR(32),reason TEXT,created BIGINT,UNIQUE(job,revision),FOREIGN KEY(job) REFERENCES jobs(id), FOREIGN KEY(domain,version_id) REFERENCES versions(domain,id));
    paper_authors(metadata_id CHAR(32),local_id VARCHAR(80),ordinal INT,name TEXT,PRIMARY KEY(metadata_id,local_id),FOREIGN KEY(metadata_id) REFERENCES paper_metadata(id));
    paper_affiliations(metadata_id CHAR(32),local_id VARCHAR(80),ordinal INT,name TEXT,PRIMARY KEY(metadata_id,local_id),FOREIGN KEY(metadata_id) REFERENCES paper_metadata(id));
    paper_author_affiliations(metadata_id CHAR(32),author_id VARCHAR(80),affiliation_id VARCHAR(80),PRIMARY KEY(metadata_id,author_id,affiliation_id),FOREIGN KEY(metadata_id,author_id) REFERENCES paper_authors(metadata_id,local_id),FOREIGN KEY(metadata_id,affiliation_id) REFERENCES paper_affiliations(metadata_id,local_id));
    review_results(job CHAR(32) PRIMARY KEY,metadata_id CHAR(32),summary TEXT,coverage VARCHAR(20),digest CHAR(64),card JSON,raw_json JSON,FOREIGN KEY(job) REFERENCES jobs(id),FOREIGN KEY(metadata_id) REFERENCES paper_metadata(id));
    review_findings(job CHAR(32),local_id VARCHAR(80),payload JSON,PRIMARY KEY(job,local_id),FOREIGN KEY(job) REFERENCES jobs(id));
    review_rules(job CHAR(32),local_id VARCHAR(80),payload JSON,PRIMARY KEY(job,local_id),FOREIGN KEY(job) REFERENCES jobs(id));
    review_evidence(job CHAR(32),local_id VARCHAR(80),payload JSON,PRIMARY KEY(job,local_id),FOREIGN KEY(job) REFERENCES jobs(id))
    """.split(";"):
        op.execute("CREATE TABLE IF NOT EXISTS " + stmt.strip())


def downgrade():
    raise RuntimeError("Use the pre-migration backup for a full rollback")
