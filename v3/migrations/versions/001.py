"""Domain keys are part of all submission -> revision -> job references."""

from alembic import op

revision = "001"
down_revision = None

SQL = """
CREATE TABLE domains(id CHAR(32) PRIMARY KEY, name VARCHAR(96) UNIQUE NOT NULL, invite CHAR(40) UNIQUE NOT NULL, model CHAR(32), skill CHAR(32), created BIGINT);
CREATE TABLE users(id CHAR(32) PRIMARY KEY, domain CHAR(32), name VARCHAR(64) UNIQUE NOT NULL, pw VARCHAR(200) NOT NULL, level TINYINT NOT NULL, disabled BOOLEAN DEFAULT FALSE, created BIGINT, last_login BIGINT, FOREIGN KEY(domain) REFERENCES domains(id), CHECK((domain IS NULL AND level=0) OR (domain IS NOT NULL AND level IN(1,2))), admin_domain CHAR(32) GENERATED ALWAYS AS (IF(level=1,domain,NULL)) STORED UNIQUE);
CREATE TABLE logins(digest CHAR(64) PRIMARY KEY, user_id CHAR(32), expires BIGINT, purpose VARCHAR(12), INDEX(user_id), FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE profiles(id CHAR(32) PRIMARY KEY, domain CHAR(32) NOT NULL, kind VARCHAR(8), name VARCHAR(96), config JSON, enabled BOOLEAN, removed BOOLEAN DEFAULT FALSE, created BIGINT, UNIQUE(domain,id), FOREIGN KEY(domain) REFERENCES domains(id));
CREATE TABLE bundles(profile CHAR(32), path VARCHAR(600) COLLATE utf8mb4_bin, data LONGBLOB, mode INT, PRIMARY KEY(profile,path), FOREIGN KEY(profile) REFERENCES profiles(id));
CREATE TABLE submissions(id CHAR(32) PRIMARY KEY, domain CHAR(32) NOT NULL, owner CHAR(32) NOT NULL, title VARCHAR(220), state VARCHAR(20), latest INT, created BIGINT, updated BIGINT, UNIQUE(domain,id), FOREIGN KEY(domain) REFERENCES domains(id), FOREIGN KEY(owner) REFERENCES users(id), INDEX(domain,updated), INDEX(owner,updated));
CREATE TABLE versions(id CHAR(32) PRIMARY KEY, domain CHAR(32) NOT NULL, submission CHAR(32), num INT NOT NULL, created BIGINT, UNIQUE(domain,id), UNIQUE(submission,num), FOREIGN KEY(domain,submission) REFERENCES submissions(domain,id));
CREATE TABLE posts(id CHAR(32) PRIMARY KEY, domain CHAR(32) NOT NULL, submission CHAR(32), author CHAR(32), version INT, kind VARCHAR(20), body JSON, created BIGINT, UNIQUE(domain,id), FOREIGN KEY(author) REFERENCES users(id), FOREIGN KEY(domain,submission) REFERENCES submissions(domain,id), INDEX(submission,created));
CREATE TABLE attachments(id CHAR(32) PRIMARY KEY, domain CHAR(32) NOT NULL, post CHAR(32), name VARCHAR(255), alias VARCHAR(60), sha CHAR(64), bytes BIGINT, FOREIGN KEY(domain,post) REFERENCES posts(domain,id));
CREATE TABLE jobs(id CHAR(32) PRIMARY KEY, domain CHAR(32) NOT NULL, version_id CHAR(32), state VARCHAR(16), config JSON, profile CHAR(32), skill CHAR(32), ticket CHAR(64), error VARCHAR(256), detail VARCHAR(512), result LONGTEXT, created BIGINT, updated BIGINT, worker CHAR(32), paused BOOLEAN DEFAULT FALSE, FOREIGN KEY(domain,version_id) REFERENCES versions(domain,id), FOREIGN KEY(domain,profile) REFERENCES profiles(domain,id), FOREIGN KEY(domain,skill) REFERENCES profiles(domain,id), INDEX(state,created), INDEX(domain,created));
CREATE TABLE events(seq BIGINT AUTO_INCREMENT PRIMARY KEY, job CHAR(32), stage VARCHAR(512), payload JSON, created BIGINT, FOREIGN KEY(job) REFERENCES jobs(id), INDEX(job,seq));
CREATE TABLE artifacts(job CHAR(32) PRIMARY KEY, data LONGBLOB, FOREIGN KEY(job) REFERENCES jobs(id));
CREATE TABLE actions(seq BIGINT AUTO_INCREMENT PRIMARY KEY, actor CHAR(32), verb VARCHAR(64), subject CHAR(32), created BIGINT);
CREATE TABLE dedupe(actor CHAR(32), token CHAR(36), target CHAR(32), PRIMARY KEY(actor,token));
CREATE TABLE heartbeats(id CHAR(32) PRIMARY KEY, updated BIGINT);
"""


def upgrade():
    for statement in SQL.strip().rstrip(";").split(";"):
        op.execute(statement.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS "))


def downgrade():
    raise RuntimeError("Restore a verified backup to roll back the initial schema")
