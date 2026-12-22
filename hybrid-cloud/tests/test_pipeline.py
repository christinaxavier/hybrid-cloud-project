import json

import boto3
import pytest
from conftest import make_rule
from moto import mock_aws

from pipeline import cli, ec2, firewall, k3s, private, serverless
from pipeline.remote import PipelineError
from sample_app.app import app as sample
from sample_app.lambda_function import handler


@pytest.fixture
def aws(monkeypatch):
    """A fake AWS account. Nothing here reaches the real one."""
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(key, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setattr(ec2, "public_ip", lambda: "203.0.113.7")
    with mock_aws():
        yield boto3.client("ec2", region_name="us-east-1")


@pytest.fixture
def server(aws):
    group = aws.create_security_group(GroupName="cirrus", Description="x")["GroupId"]
    image = aws.describe_images()["Images"][0]["ImageId"]
    aws.run_instances(ImageId=image, MinCount=1, MaxCount=1, SecurityGroupIds=[group],
                      TagSpecifications=[{"ResourceType": "instance",
                                          "Tags": [{"Key": "Project", "Value": "cirrus"}]}])
    return group


def ingress(aws, group):
    found = aws.describe_security_groups(GroupIds=[group])["SecurityGroups"][0]["IpPermissions"]
    return firewall._flatten(found)


def test_security_group_follows_the_rules(aws, server):
    admin = ("tcp", 22, 22, "203.0.113.7/32")
    firewall.apply_security_group([make_rule(), make_rule(port=443, source="::/0")])
    assert ingress(aws, server) == {admin, ("tcp", 80, 80, "0.0.0.0/0"), ("tcp", 443, 443, "::/0")}
    firewall.apply_security_group([make_rule(port=8080)])
    assert ingress(aws, server) == {admin, ("tcp", 8080, 8080, "0.0.0.0/0")}


def test_missing_server_is_explained(aws):
    with pytest.raises(PipelineError, match="CloudFormation"):
        ec2.find_server()


def test_lambda_package_answers():
    assert serverless.package()[:2] == b"PK"
    body = json.loads(handler({"deploy_id": "abc"}, None)["body"])
    assert body["deploy_id"] == "abc" and body["status"] == "ok"


def test_k3s_manifest_keeps_variable_names():
    text = k3s.manifest("abc123", "virtualbox")
    assert 'name: CIRRUS_DEPLOY_ID, value: "abc123"' in text and "__" not in text


def test_sample_app():
    assert sample.test_client().get("/health").get_json()["status"] == "ok"
    assert b"It is running" in sample.test_client().get("/").data


@pytest.mark.parametrize("bad", [{"provider": "gcp"}, {"runtime": "podman"}, {"tag": "x; reboot"},
                                 {"provider": "ec2", "runtime": "k3s"}])
def test_bad_settings_stop_the_pipeline(settings, capsys, bad):
    settings(**bad)
    assert cli.main(["select"]) == 1
    assert "CIRRUS_ERROR" in capsys.readouterr().out


def test_hyperv_without_windows_support(settings, monkeypatch, capsys):
    monkeypatch.setattr(private, "vagrant_exe", lambda: "vagrant")
    monkeypatch.setattr(private, "hyperv_installed", lambda: False)
    settings(provider="hyperv")
    assert cli.main(["select"]) == 1
    assert "Windows Pro" in capsys.readouterr().out


def test_firewall_is_refused_for_lambda(settings):
    settings(provider="lambda")
    assert cli.main(["firewall"]) == 1
