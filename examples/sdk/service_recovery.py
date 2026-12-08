"""A completed service result survives an orderly restart; no automatic solver resume."""

import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from pathopt.schedule_templates import flexible_jobs
from pathopt.service import Client, serve


def main():
    model = flexible_jobs([[[(0, 2)], [(1, 2)]], [[(0, 2)], [(1, 2)]]], 2)
    with TemporaryDirectory() as directory:
        database = Path(directory) / "jobs.sqlite"
        job_id = None
        for _ in range(2):
            server, manager = serve(port=0, max_workers=1, job_store=database)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = Client(f"http://127.0.0.1:{server.server_port}")
                if job_id is None:
                    job_id = client.submit("jobshop", model.model_dump_json(), seconds=2, format="mode_json")
                    result = client.wait(job_id, timeout=20)
                else:
                    result = client.job(job_id, solution=True)
                    assert result["recovery"]["revalidated"] is False
                assert result["status"] == "completed" and result["best_objective"] == 6
            finally:
                server.shutdown()
                manager.close()
                server.server_close()
        print("Recovered completed job", job_id, "with makespan", result["best_objective"])


if __name__ == "__main__":
    main()
