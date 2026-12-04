import pytest

from infradb import dvc


def test_failing_dvc_command_raises_with_its_output(tmp_path):
    with pytest.raises(dvc.DvcError) as failure:
        dvc.run("status", cwd=tmp_path)
    message = str(failure.value)
    assert message.startswith("dvc status failed:")
    assert "not inside of a DVC repository" in message


def test_failure_output_never_shows_a_secret(tmp_path):
    with pytest.raises(dvc.DvcError) as failure:
        dvc.run(
            "remote", "modify", "nope", "password", "Apikey s3cret", cwd=tmp_path, secret="s3cret"
        )
    assert "s3cret" not in str(failure.value)
    assert "***" in str(failure.value)
