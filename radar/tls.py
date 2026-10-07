"""Pašparakstīts TLS sertifikāts lokālajam tīklam.

Telefonu pārlūki atļauj kameru (getUserMedia) tikai drošā kontekstā (HTTPS), tāpēc run.py
palaiž otru serveri (noklusējumā :8443) ar šo sertifikātu. SAN satur localhost, datora vārdu un
visas LAN IPv4 adreses; sertifikāts tiek pārģenerēts, ja adreses mainās vai tuvojas termiņš.
Glabāšana: <data_dir>/tls/{cert.pem,key.pem,meta.json}.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import json
import logging
import re
import socket
import sys
from pathlib import Path

log = logging.getLogger("radar.tls")
VALID_DAYS = 397          # Apple ierobežojums TLS servera sertifikātiem (≤ 398 d.)


def lan_ips() -> list[str]:
    """Šī datora IPv4 adreses lokālajā tīklā (primārā pirmā). Bez 127.x un 169.254.x."""
    ips: list[str] = []
    try:  # primārā saskarne: UDP "savienojums" pakešu nesūta
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("192.0.2.1", 9))
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.append(info[4][0])
    except OSError:
        pass
    out = []
    for ip in ips:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_loopback or a.is_link_local or a.is_unspecified or ip in out:
            continue
        out.append(ip)
    return out


_VIRTUAL = re.compile(r"vpn|wireguard|wg\d|tap|tun|vethernet|virtual|hyper-v|vmware|vbox|wsl|docker|zerotier|"
                      r"tailscale|hamachi|loopback|bluetooth", re.I)
_cand_cache: tuple[float, list] = (0.0, [])


def lan_candidates() -> list[dict]:
    """LAN adreses ar saskarnes nosaukumu, sakārtotas pēc piemērotības telefonam (fiziskā DHCP
    Wi-Fi/Ethernet saskarne pirmā, VPN/virtuālās pēdējās). Kešs 60 s."""
    import subprocess
    import time
    global _cand_cache
    if time.monotonic() - _cand_cache[0] < 60 and _cand_cache[1]:
        return _cand_cache[1]
    rows = []
    try:  # psutil: ātri (~ms), saskarņu nosaukumi; PowerShell Get-NetIPAddress aukstā startā aizņem 10–20 s
        import psutil
        stats = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            st = stats.get(name)
            if st is not None and not st.isup:
                continue
            for a in addrs:
                if a.family == socket.AF_INET:
                    rows.append({"ip": a.address, "iface": name, "dhcp": False})
    except Exception as e:
        log.debug("psutil: %s", e)
    if not rows and sys.platform == "win32":
        try:
            cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-NetIPAddress -AddressFamily IPv4 | "
                   "Select-Object IPAddress,InterfaceAlias,PrefixOrigin | ConvertTo-Json -Compress")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=30,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(r.stdout.decode("utf-8", "replace") or "[]")
            for d in data if isinstance(data, list) else [data]:
                rows.append({"ip": d.get("IPAddress"), "iface": d.get("InterfaceAlias") or "",
                             "dhcp": d.get("PrefixOrigin") == 3})
        except Exception as e:
            log.debug("Get-NetIPAddress: %s", e)
    known = {r["ip"] for r in rows}
    rows += [{"ip": ip, "iface": "", "dhcp": False} for ip in lan_ips() if ip not in known]
    out = []
    for r in rows:
        try:
            a = ipaddress.ip_address(r["ip"])
        except (ValueError, TypeError):
            continue
        if a.is_loopback or a.is_link_local or a.is_unspecified:
            continue
        virtual = bool(_VIRTUAL.search(r["iface"]))
        score = ((2 if r["dhcp"] else 0) - (4 if virtual else 0) + (1 if r["ip"].startswith("192.168.") else 0)
                 + (0.5 if a.is_private else -1))
        out.append({**r, "virtual": virtual, "score": score})
    out.sort(key=lambda r: -r["score"])
    _cand_cache = (time.monotonic(), out)
    return out


def _paths(data_dir) -> tuple[Path, Path, Path]:
    d = Path(data_dir) / "tls"
    return d / "cert.pem", d / "key.pem", d / "meta.json"


def current_cert(data_dir) -> str | None:
    """Esošais sertifikāts – tas, ko HTTPS serveris ielādēja startējot (run.py → ensure_cert).
    Netiek pārģenerēts, lai vednī rādītais pirkstu nospiedums sakristu ar pasniegto sertifikātu."""
    cert_p, key_p, _ = _paths(data_dir)
    return str(cert_p) if cert_p.exists() and key_p.exists() else None


def fingerprint(cert_path) -> str:
    """SHA-256 pirkstu nospiedums (salīdzināšanai telefona brīdinājuma logā)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    c = x509.load_pem_x509_certificate(Path(cert_path).read_bytes())
    return ":".join(f"{b:02X}" for b in c.fingerprint(hashes.SHA256()))


def ensure_cert(data_dir, extra_names: list[str] | None = None, force: bool = False) -> tuple[str, str]:
    """Atgriež (cert.pem, key.pem); izveido vai pārģenerē pēc vajadzības."""
    cert_p, key_p, meta_p = _paths(data_dir)
    ips = sorted(set(lan_ips()) | {"127.0.0.1"})
    names = sorted(n for n in {"localhost", socket.gethostname().lower(), *(extra_names or [])}
                   if re.fullmatch(r"[a-z0-9]([a-z0-9.\-]{0,251}[a-z0-9])?", n))
    try:
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    now = dt.datetime.now(dt.timezone.utc)
    fresh = (cert_p.exists() and key_p.exists() and meta.get("ips") == ips and meta.get("names") == names
             and meta.get("not_after", 0) - now.timestamp() > 30 * 86400)
    if fresh and not force:
        return str(cert_p), str(key_p)

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"AI RADAR {socket.gethostname()}"[:64]),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "AI RADAR Latvija (local)")])
    san = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    not_after = now + dt.timedelta(days=VALID_DAYS)
    cert = (x509.CertificateBuilder().subject_name(subj).issuer_name(subj).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(not_after)
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, content_commitment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_p.parent.mkdir(parents=True, exist_ok=True)
    key_p.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                        serialization.NoEncryption()))
    try:
        from .go2rtc import restrict_file
        restrict_file(key_p)
    except Exception:
        pass
    cert_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    meta_p.write_text(json.dumps({"ips": ips, "names": names, "not_after": not_after.timestamp(),
                                  "sha256": hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()}),
                      encoding="utf-8")
    log.info("TLS sertifikāts izveidots: %s (IP: %s)", cert_p, ", ".join(ips))
    return str(cert_p), str(key_p)
