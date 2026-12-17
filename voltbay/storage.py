"""Where things are kept. Laptop: files under state/. Google Cloud (VB_STORE=gcp):
bot setup versions in Firestore, audit reports in a Cloud Storage bucket."""
import json, os, pathlib

GCP = os.environ.get("VB_STORE") == "gcp"
_fs = _bucket = None


def home() -> pathlib.Path:
    p = pathlib.Path(os.environ.get("VB_HOME", "state"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def _firestore():
    global _fs
    if _fs is None:
        from google.cloud import firestore
        _fs = firestore.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    return _fs


def _gcs():
    global _bucket
    if _bucket is None:
        from google.cloud import storage
        _bucket = storage.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT")).bucket(os.environ["VB_BUCKET"])
    return _bucket


# kind "setup" -> Firestore collection; kind "reports" -> bucket folder
def put(kind: str, name: str, obj: dict) -> None:
    if GCP and kind == "setup":
        _firestore().collection("voltbay_setup").document(name).set(obj)
    elif GCP:
        _gcs().blob(f"{kind}/{name}.json").upload_from_string(
            json.dumps(obj, indent=1, ensure_ascii=False), content_type="application/json")
    else:
        d = home() / kind
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.json").write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


def get(kind: str, name: str) -> dict | None:
    if GCP and kind == "setup":
        doc = _firestore().collection("voltbay_setup").document(name).get()
        return doc.to_dict() if doc.exists else None
    if GCP:
        b = _gcs().blob(f"{kind}/{name}.json")
        return json.loads(b.download_as_text()) if b.exists() else None
    p = home() / kind / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def names(kind: str) -> list[str]:
    """Names in this kind, oldest first."""
    if GCP and kind == "setup":
        return [d.id for d in _firestore().collection("voltbay_setup").list_documents()]
    if GCP:
        blobs = sorted(_gcs().list_blobs(prefix=f"{kind}/"), key=lambda b: b.updated)
        return [b.name[len(kind) + 1:-5] for b in blobs if b.name.endswith(".json")]
    d = home() / kind
    return [p.stem for p in sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime)] if d.exists() else []


def delete(kind: str, name: str) -> None:
    if GCP and kind == "setup":
        _firestore().collection("voltbay_setup").document(name).delete()
    elif GCP:
        _gcs().blob(f"{kind}/{name}.json").delete()
    else:
        (home() / kind / f"{name}.json").unlink(missing_ok=True)
