"""Several things that wait, at the same time."""
import contextvars
from concurrent.futures import ThreadPoolExecutor


def together(jobs):
    """{name: what each job gives}. For jobs that wait for another system, such as the renderer. None of them may use the database session of the request."""
    if len(jobs) < 2:
        return {name: job() for name, job in jobs.items()}
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        # With the ID of the request, so that the log says which one it was.
        running = {name: pool.submit(contextvars.copy_context().run, job) for name, job in jobs.items()}
        return {name: job.result() for name, job in running.items()}
