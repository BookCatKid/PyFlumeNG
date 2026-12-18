"""Offline request contracts traced from Flume Android 1.10.3."""

import pytest

from pyflumeng import FlumeCapabilityError, FlumeClient, Leak, PersonalAuth, PortalAuth
from pyflumeng.constants import PORTAL_API_URL

from .constants import CONST_FLUME_TOKEN

USER = f"{PORTAL_API_URL}/users/user_id"
DEVICE = f"{USER}/devices/d"


@pytest.fixture
def client():
    return FlumeClient(PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN))


def test_feedback_follows_existing_answers(client, requests_mock):
    url = f"{DEVICE}/leaks/42/feedback"
    requests_mock.post(url, json={"data": [{"id": 9}]})
    requests_mock.patch(url, json={"data": []})
    leak = Leak(device_id="d", id=42, feedback=None)
    answers = {
        "classification": "LEAK",
        "is_damaging": "NO",
        "discovery_time": "ONE_DAY",
    }
    assert client.submit_leak_feedback(leak, answers).id == 9
    assert requests_mock.last_request.json() == answers
    leak.feedback = answers
    correction = {"classification": "NOT_LEAK", "is_helpful": False}
    assert client.submit_leak_feedback(leak, correction) is None
    assert requests_mock.last_request.method == "PATCH"
    assert requests_mock.last_request.json() == correction
    with pytest.raises(ValueError):
        client.submit_leak_feedback(Leak(device_id="d"), answers)


def test_dismiss_prompt_and_configure_expected_usage(client, requests_mock):
    requests_mock.post(DEVICE + "/leaks/dismiss", json={"data": []})
    client.dismiss_leak_feedback("d")
    assert not requests_mock.last_request.body
    requests_mock.patch(
        DEVICE + "/rules/usage-alerts/4/expected-usage-config", json={"data": []}
    )
    config = {
        "enabled": True,
        "origin": "FEEDBACK",
        "duration_backstop": 24,
        "anchor_leak_id": 42,
    }
    client.update_expected_usage_config("d", 4, config)
    assert requests_mock.last_request.json() == config


def test_location_transfer_preserves_source_by_default(client, requests_mock):
    requests_mock.post(
        USER + "/locations/1/data-transfer", json={"data": [{"id": "job"}]}
    )
    with pytest.raises(ValueError):
        client.start_data_transfer("1", 1)
    assert not requests_mock.called
    assert client.start_data_transfer(1, 2).id == "job"
    assert requests_mock.last_request.json() == {
        "dest_location_id": 2,
        "delete_old_location": False,
    }
    client.start_data_transfer(1, 2, delete_old_location=True)
    assert requests_mock.last_request.json()["delete_old_location"] is True


def test_link_and_verify_selected_device(client, requests_mock):
    auth = {"access_token": "example-access", "refresh_token": "example-refresh"}
    device = {
        "deviceId": "v",
        "token": "example-device",
        "type": "Valve",
        "name": "Main",
    }
    requests_mock.post(
        PORTAL_API_URL + "/integration-products/3/authenticate",
        json={"data": [{"auth": auth, "devices": [device]}]},
    )
    link = client.authenticate_integration(3, code="test-code", state="test-state")
    assert requests_mock.last_request.json() == {
        "code": "test-code",
        "state": "test-state",
    }
    assert link.devices[0].deviceId == "v"
    assert "example-" not in repr((link, link.devices, link.auth))
    requests_mock.post(DEVICE + "/integrations", json={"data": [{"id": 8}]})
    assert client.establish_integration("d", 3, link.auth, link.devices[0]).id == 8
    assert requests_mock.last_request.json() == {
        "auth": auth,
        "device": device,
        "product_id": 3,
    }
    requests_mock.post(DEVICE + "/integrations/8/image", json={"data": []})
    client.upload_integration_image("d", 8, "YWJj")
    assert requests_mock.last_request.json() == {"image": "YWJj"}
    requests_mock.post(DEVICE + "/integrations/8/verify", json={"data": []})
    client.verify_integration("d", 8, insurer_id=13)
    assert requests_mock.last_request.json() == {"insurer_id": 13}


def test_meter_setup(client, requests_mock):
    requests_mock.post(
        PORTAL_API_URL + "/meters/compatibility",
        json={"data": [{"visibility": "CLEAR"}]},
    )
    assert client.check_meter_compatibility({"text": ["brand"]}).visibility == "CLEAR"
    assert requests_mock.last_request.json() == {"text": ["brand"]}
    requests_mock.post(DEVICE + "/meters", json={"data": [{"id": 3}]})
    assert client.upload_meter_information("d", {"image": "YWJj"}).id == 3
    assert requests_mock.last_request.json() == {"image": "YWJj"}
    requests_mock.post(DEVICE + "/orient", json={"data": []})
    client.start_orientation("d", installing=False)
    assert requests_mock.last_request.json() == {"installing": False}


def test_delete_all_is_account_scoped(client, requests_mock):
    personal = FlumeClient(
        PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)
    )
    with pytest.raises(FlumeCapabilityError):
        personal.delete_all_notifications()
    assert not requests_mock.called
    requests_mock.delete(USER + "/notifications", json={"data": []})
    client.delete_all_notifications()
    assert not requests_mock.last_request.body
