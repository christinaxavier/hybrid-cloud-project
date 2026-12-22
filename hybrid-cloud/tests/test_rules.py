import json

import pytest
from conftest import make_rule

from cirrus.rules import clean_rule, sg_permissions, ufw_commands
from pipeline.firewall import parse_rules, ufw_script
from pipeline.remote import PipelineError


@pytest.mark.parametrize("change", [
    {"name": ""}, {"port": 0}, {"port": 70000}, {"port": "x"}, {"protocol": "icmp"},
    {"source": "everyone"}, {"action": "drop"}, {"scope": "all"},
    {"source": "1.2.3.4; reboot"},
])
def test_invalid_rules(change):
    assert clean_rule(make_rule(**change))[1]


@pytest.mark.parametrize("source", ["0.0.0.0/0", "::/0", "0.0.0.0/1"])
def test_ssh_cannot_be_open_to_everyone(source):
    assert "SSH" in clean_rule(make_rule(port=22, source=source))[1]


def test_deny_is_private_only():
    assert "Security Groups" in clean_rule(make_rule(action="deny", scope="both"))[1]
    assert clean_rule(make_rule(action="deny", scope="private"))[1] is None


def test_ufw_puts_deny_first_and_skips_public():
    rules = [make_rule(), make_rule(port=443, scope="public"),
             make_rule(source="10.0.0.5/32", action="deny", scope="private")]
    assert ufw_commands(rules) == ["sudo ufw deny from 10.0.0.5/32 to any port 80 proto tcp",
                                   "sudo ufw allow 80/tcp"]


def test_admin_access_is_opened_before_ufw_is_enabled():
    script = ufw_script([])
    assert script.index("cirrus-admin") < script.index("--force enable")


def test_security_group_always_keeps_admin_ssh():
    assert sg_permissions([make_rule(scope="private")], "203.0.113.7") == {("tcp", 22, 22, "203.0.113.7/32")}


def test_pipeline_validates_rules_again():
    for bad in ("nope", "{}", json.dumps([make_rule(protocol="tcp; reboot")]), "[1]"):
        with pytest.raises(PipelineError):
            parse_rules(bad)
