"""The service-role download must not follow a path out of the user's folder."""

from __future__ import annotations

import uuid

import pytest

from jobpilot.worker.paths import quote_storage_path, safe_resume_path


def test_resume_path_stays_in_the_user_folder() -> None:
    user_id = str(uuid.uuid4())
    file_id = str(uuid.uuid4())
    path = f"{user_id}/{file_id}.pdf"
    assert safe_resume_path(user_id, path) == path
    assert quote_storage_path(path) == path


@pytest.mark.parametrize(
    "suffix",
    [
        "/../../other/secret.pdf",
        "/../secret.pdf",
        "/%2e%2e/secret.pdf",
        "/foo/../../secret.pdf",
        "/..%2fsecret.pdf",
        "/foo\\..\\secret.pdf",
        "/foo//secret.pdf",
        "/file name.pdf",
        "/.hidden.pdf",
    ],
)
def test_resume_path_rejects_traversal(suffix: str) -> None:
    user_id = str(uuid.uuid4())
    with pytest.raises(ValueError, match="unsafe resume path"):
        safe_resume_path(user_id, f"{user_id}{suffix}")


def test_resume_path_rejects_another_users_prefix() -> None:
    owner = str(uuid.uuid4())
    other = str(uuid.uuid4())
    with pytest.raises(ValueError, match="unsafe resume path"):
        safe_resume_path(owner, f"{other}/{uuid.uuid4()}.pdf")
