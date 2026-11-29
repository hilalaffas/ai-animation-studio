
import os

import boto3

from botocore.config import Config


def get_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        region_name=os.getenv("S3_REGION", "us-east-1"),
        config=Config(
            signature_version="s3v4",
            s3={
                "addressing_style": "path",
            },
        ),
    )


def create_project_prefixes(
    s3,
    bucket: str,
    project_id: str,
):
    folders = [
        "01-story/",
        "02-script/",
        "03-storyboard/",
        "04-characters/",
        "05-backgrounds/",
        "06-audio/",
        "07-animation/",
        "08-compositing/",
        "09-renders/",
        "10-exports/",
        "assets/",
    ]

    try:
        for folder in folders:
            s3.put_object(
                Bucket=bucket,
                Key=f"projects/{project_id}/{folder}",
                Body=b"",
            )

    except Exception:
        try:
            delete_project_prefixes(
                s3=s3,
                bucket=bucket,
                project_id=project_id,
            )
        except Exception:
            pass

        raise


def delete_project_prefixes(
    s3,
    bucket: str,
    project_id: str,
):
    prefix = f"projects/{project_id}/"

    paginator = s3.get_paginator("list_objects_v2")

    for page in paginator.paginate(
        Bucket=bucket,
        Prefix=prefix,
    ):
        objects = [
            {"Key": item["Key"]}
            for item in page.get("Contents", [])
        ]

        if objects:
            s3.delete_objects(
                Bucket=bucket,
                Delete={
                    "Objects": objects,
                },
            )


def upload_asset(
    s3,
    bucket: str,
    object_key: str,
    file_obj,
    content_type: str,
):
    s3.upload_fileobj(
        file_obj,
        bucket,
        object_key,
        ExtraArgs={
            "ContentType": content_type,
        },
    )


def download_asset(
    s3,
    bucket: str,
    object_key: str,
):
    return s3.get_object(
        Bucket=bucket,
        Key=object_key,
    )


def delete_asset(
    s3,
    bucket: str,
    object_key: str,
):
    s3.delete_object(
        Bucket=bucket,
        Key=object_key,
    )


def check_storage_connection():
    s3 = get_s3_client()
    bucket = os.environ["S3_BUCKET"]

    s3.head_bucket(
        Bucket=bucket,
    )

    return {
        "status": "connected",
        "provider": "RustFS",
        "bucket": bucket,
    }
