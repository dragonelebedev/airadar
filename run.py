"""AI RADAR Latvija — palaišana.  python run.py [--port 8080] [--https-port 8443]"""
import argparse
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_SECRET_QS = None


class _RedactQuery(logging.Filter):
    """uvicorn piekļuves žurnālā aizstāj ?token= / ?key= vērtības (sesijas un telefona atslēgas) ar ***."""
    def filter(self, record):
        global _SECRET_QS
        if _SECRET_QS is None:
            import re
            _SECRET_QS = re.compile(r"(?i)([?&](?:token|key|access_token|auth)=)[^&\s]+")
        if isinstance(record.args, tuple) and len(record.args) >= 3 and isinstance(record.args[2], str):
            a = list(record.args)
            a[2] = _SECRET_QS.sub(r"\1***", a[2])
            record.args = tuple(a)
        return True
sys.path.insert(0, str(ROOT))

# Datubāzi un pierādījumus neglabājam OneDrive sinhronizētā mapē (SQLite bojāšanās risks)
if "AIRADAR_DATA" not in os.environ and "onedrive" in str(ROOT).lower():
    os.environ["AIRADAR_DATA"] = str(Path.home() / "AIRadarData")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--https-port", type=int, default=None, help="telefona kameru HTTPS ports (0 = izslēgts)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import cv2
    cv2.setNumThreads(0)    # OpenCV 5 "Concurrency" + torch vienā procesā → "Unknown C++ exception"
    from radar.config import data_dir, load_system
    cfg = load_system()
    s = cfg["system"]
    import uvicorn
    host = a.host or s.get("host", "0.0.0.0")
    port = a.port or int(s.get("port", 8080))
    https_port = a.https_port if a.https_port is not None else int(s.get("https_port", 8443) or 0)
    from radar.server import app        # viens aplikācijas objekts abiem serveriem (kopīgs Manager un PushHub)
    servers = [uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="info"))]
    if https_port:
        try:
            from radar import tls
            cert, key = tls.ensure_cert(data_dir(cfg))
            # lifespan="off": Manager startē tikai HTTP serveris (viena aplikācija, viens Manager)
            servers.append(uvicorn.Server(uvicorn.Config(app, host=host, port=https_port, log_level="info",
                                                         lifespan="off", ssl_certfile=cert, ssl_keyfile=key)))
        except Exception as e:
            logging.getLogger("radar").warning("HTTPS (:%s) netiek palaists: %s", https_port, e)
    logging.getLogger("uvicorn.access").addFilter(_RedactQuery())   # pēc Config (tas pārkonfigurē žurnālus)
    if len(servers) == 1:
        servers[0].run()
        return
    import asyncio

    async def _serve():
        tasks = [asyncio.create_task(sv.serve()) for sv in servers]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for sv in servers:          # viens apstājās (Ctrl+C vai aizņemts ports) → apturēt arī otru
            sv.should_exit = True
        await asyncio.gather(*tasks, return_exceptions=True)

    try:
        asyncio.run(_serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
