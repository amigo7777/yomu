import time
from pathlib import Path

from .config import settings

_s3 = None


def _local() -> bool:
    return settings.storage_backend != "s3"


def _client():
    global _s3
    if _s3 is None:
        import boto3
        from botocore.config import Config

        _s3 = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name="us-east-1",
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
    return _s3


def _path(key: str) -> Path:
    root = Path(settings.storage_dir).resolve()
    p = (root / key).resolve()
    if root not in p.parents:
        raise ValueError("Недопустимый путь файла")
    return p


def ensure_bucket(retries: int = 20) -> None:
    if _local():
        Path(settings.storage_dir).mkdir(parents=True, exist_ok=True)
        return
    from botocore.exceptions import ClientError

    for _ in range(retries):
        try:
            _client().head_bucket(Bucket=settings.s3_bucket)
            return
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchBucket", "NotFound"):
                _client().create_bucket(Bucket=settings.s3_bucket)
                return
            time.sleep(1.5)
        except Exception:
            time.sleep(1.5)
    raise RuntimeError("Хранилище файлов (S3) недоступно")


def put_file(key: str, data: bytes) -> None:
    if _local():
        p = _path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    else:
        _client().put_object(Bucket=settings.s3_bucket, Key=key, Body=data)


def get_file(key: str) -> bytes:
    if _local():
        return _path(key).read_bytes()
    return _client().get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read()


def delete_file(key: str) -> None:
    try:
        if _local():
            _path(key).unlink(missing_ok=True)
        else:
            _client().delete_object(Bucket=settings.s3_bucket, Key=key)
    except Exception:
        pass
