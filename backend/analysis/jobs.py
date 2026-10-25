import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

MAX_RUNNING = 2

log = logging.getLogger("jobs")


class JobRejected(RuntimeError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Job:
    id: str
    company_uid: str
    params: dict
    status: str = "queued"
    created_at: str = field(default_factory=_now)
    finished_at: str | None = None
    results: list = field(default_factory=list)
    error: str | None = None


class JobManager:
    def __init__(self, max_running=MAX_RUNNING):
        self.max_running = max_running
        self.jobs = {}
        self.lock = threading.Lock()

    def running(self):
        return [job for job in self.jobs.values() if job.status in ("queued", "running")]

    def start(self, company_uid, params, work):
        with self.lock:
            active = self.running()
            if any(job.company_uid == company_uid for job in active):
                raise JobRejected(f"analysis for {company_uid} is already running")
            if len(active) >= self.max_running:
                raise JobRejected(f"{len(active)} analyses are already running, try later")
            job = Job(id=uuid.uuid4().hex, company_uid=company_uid, params=params)
            self.jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, work), name=f"analysis-{company_uid}", daemon=True).start()
        return job

    def _run(self, job, work):
        job.status = "running"
        try:
            job.results = [{"status": status, "insight_id": insight_id} for status, insight_id in work()]
            job.status = "done"
        except Exception as e:
            log.exception("analysis for %s failed", job.company_uid)
            job.status, job.error = "failed", str(e)[:500]
        job.finished_at = _now()

    def get(self, job_id):
        return self.jobs.get(job_id)
