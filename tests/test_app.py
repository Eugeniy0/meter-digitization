"""Automated tests for the meter digitization web app."""

from __future__ import annotations

import io

import pytest

from app import create_app
from app.anomalies import detect_anomalies


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import app as package

    monkeypatch.setattr(package, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(package, "UPLOAD_DIR", tmp_path / "uploads")
    application = create_app({"TESTING": True, "SECRET_KEY": "test"})
    return application.test_client()


def test_register_login_device_readings_and_reports(client):
    assert client.post(
        "/register", data={"username": "worker", "password": "password1"}, follow_redirects=True
    ).status_code == 200
    assert "Приборы учёта" in client.post(
        "/login", data={"username": "worker", "password": "password1"}, follow_redirects=True
    ).data.decode("utf-8", "ignore")
    assert client.post(
        "/devices/new",
        data={"kind": "electricity", "serial": "E-1", "location": "Коридор", "digits": "6", "dials": "1"},
        follow_redirects=True,
    ).status_code == 200
    for date, value in [
        ("2026-01-01T10:00", 100),
        ("2026-01-04T10:00", 105),
        ("2026-01-05T10:00", 190),
    ]:
        client.post(
            "/devices/1/readings/new",
            data={"value": str(value), "reading_at": date, "note": ""},
            follow_redirects=True,
        )
    history = client.get("/devices/1/history").data.decode("utf-8", "ignore")
    assert "Резкий рост" in history
    assert client.get("/devices/1/export.csv").status_code == 200
    assert client.get("/devices/1/export.xlsx").status_code == 200
    client.post("/devices/1/readings/3", data={"value": "106"}, follow_redirects=True)
    corrected = client.get("/devices/1/history").data.decode("utf-8", "ignore")
    assert "106" in corrected
    # After a manual correction the stale anomaly badge must disappear.
    assert "Резкий рост" not in corrected


def _login_and_device(client):
    client.post("/register", data={"username": "user2", "password": "password2"})
    client.post("/login", data={"username": "user2", "password": "password2"})
    client.post(
        "/devices/new",
        data={"kind": "water", "serial": "W-9", "location": "Кухня", "digits": "6", "dials": "1"},
    )


def _test_image(tmp_path):
    import cv2
    import numpy as np

    image = np.full((140, 420, 3), 255, dtype=np.uint8)
    cv2.putText(image, "100123", (20, 105), cv2.FONT_HERSHEY_SIMPLEX, 2.6, (0, 0, 0), 6, cv2.LINE_AA)
    path = tmp_path / "meter.png"
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())
    return path


def test_photo_confirmation_step_and_manual_flag(client, tmp_path):
    import io

    _login_and_device(client)
    image = _test_image(tmp_path)
    with image.open("rb") as handle:
        data = {"photo": (io.BytesIO(handle.read()), "meter.png"), "reading_at": "2026-02-01T10:00"}
        response = client.post("/devices/1/readings/new", data=data, follow_redirects=False)
    text = response.data.decode("utf-8", "ignore")
    assert response.status_code == 200
    assert 'id="reading-form"' in text
    # The confirmation step must not save the reading yet.
    history = client.get("/devices/1/history").data.decode("utf-8", "ignore")
    assert "2026-02-01T10:00" not in history
    # Second step: corrected value with original preserved.
    client.post(
        "/devices/1/readings/new",
        data={"value": "100125", "original_value": "100123", "reading_at": "2026-02-01T10:00"},
        follow_redirects=True,
    )
    history = client.get("/devices/1/history").data.decode("utf-8", "ignore")
    assert "100125" in history and "100123" in history and "да" in history


def test_recognition_reads_cyrillic_path(tmp_path):
    import cv2
    import numpy as np

    from app.recognition import recognize

    folder = tmp_path / "кириллица"  # non-ASCII path, as on Windows with a Russian user name
    folder.mkdir()
    image = np.full((150, 460, 3), 255, dtype=np.uint8)
    cv2.putText(image, "100123", (20, 112), cv2.FONT_HERSHEY_SIMPLEX, 2.8, (0, 0, 0), 6, cv2.LINE_AA)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path = folder / "meter.png"
    path.write_bytes(encoded.tobytes())
    result = recognize(path, digits=6)
    assert set(result) >= {"value", "confidence", "text", "method"}


def test_csrf_protection(tmp_path, monkeypatch):
    import re

    import app as package

    monkeypatch.setattr(package, "DB_PATH", tmp_path / "csrf.db")
    monkeypatch.setattr(package, "UPLOAD_DIR", tmp_path / "uploads")
    application = create_app(
        {"TESTING": True, "CSRF_PROTECT_TESTS": True, "SECRET_KEY": "csrf-test"}
    )
    client = application.test_client()
    page = client.get("/register").data.decode("utf-8")
    token = re.search(r'name="_csrf_token" value="([^"]+)"', page).group(1)

    rejected = client.post(
        "/register", data={"username": "nocsrf", "password": "password1"}
    )
    assert rejected.status_code == 400

    accepted = client.post(
        "/register",
        data={"username": "nocsrf", "password": "password1", "_csrf_token": token},
    )
    assert accepted.status_code == 302


def test_batch_upload_saves_confirmed_rows(client, tmp_path):
    _login_and_device(client)
    image = _test_image(tmp_path)
    with image.open("rb") as handle:
        response = client.post(
            "/devices/1/readings/batch",
            data={"action": "recognize", "photos": [(io.BytesIO(handle.read()), "a.png")]},
            content_type="multipart/form-data",
        )
    assert response.status_code == 200
    page = response.data.decode("utf-8", "ignore")
    assert "Результаты распознавания" in page
    saved = client.post(
        "/devices/1/readings/batch",
        data={
            "action": "save",
            "row_count": "2",
            "value_0": "123456",
            "original_0": "123000",
            "image_0": "",
            "date_0": "2026-03-01T10:00",
            "keep_0": "1",
            # Second row was not recognized: the value is typed by hand.
            "value_1": "777",
            "original_1": "",
            "image_1": "",
            "date_1": "2026-03-02T10:00",
            "keep_1": "1",
        },
        follow_redirects=True,
    )
    history = saved.data.decode("utf-8", "ignore")
    assert "123456" in history and "123000" in history
    assert "777" in history


def test_numeric_normalization_keeps_lcd_decimal():
    from app.recognition import _normalize_numeric

    assert _normalize_numeric("492.80 kWh") == "492.80"
    assert _normalize_numeric("0,88") == "0.88"
    assert _normalize_numeric("0001013m3") == "0001013"
    assert _normalize_numeric("18-162436") == "18162436"


def test_extra_digits_become_fraction():
    from app.recognition import _split_reading

    assert _split_reading("1175697", 6) == ("117569.7", 117569.7)
    assert _split_reading("438653", 5) == ("43865.3", 43865.3)
    assert _split_reading("100717", 6) == ("100717", 100717.0)
    assert _split_reading("492.80", 3) == ("492.80", 492.8)


def test_training_page_saves_labels(tmp_path, monkeypatch):
    import json

    from werkzeug.security import generate_password_hash

    import app as package
    from app import training

    monkeypatch.setattr(package, "DB_PATH", tmp_path / "train.db")
    monkeypatch.setattr(package, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(training, "SAMPLES", tmp_path / "samples")
    monkeypatch.setattr(training, "LABELS", tmp_path / "samples" / "labels.json")
    application = create_app({"TESTING": True, "SECRET_KEY": "t"})

    con = package._connect()
    con.execute(
        "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
        ("boss", generate_password_hash("password1")),
    )
    con.commit()
    con.close()

    client = application.test_client()
    client.post("/login", data={"username": "boss", "password": "password1"})
    image = _test_image(tmp_path)
    response = client.post(
        "/training/upload",
        data={
            "value": "1465",
            "digits": "8",
            "kind": "water",
            "photos": [(io.BytesIO(image.read_bytes()), "meter.png")],
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "Сохранено фото: 1" in response.data.decode("utf-8", "ignore")
    labels = json.loads((tmp_path / "samples" / "labels.json").read_text(encoding="utf-8"))
    assert list(labels.values())[0]["value"] == 1465
    assert client.get("/training/").status_code == 200


def test_digit_model_inference():
    import cv2
    import numpy as np

    from app.digit_model import available, classify

    assert available()
    image = np.full((80, 60), 255, dtype=np.uint8)
    cv2.putText(image, "7", (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 2.0, 0, 5, cv2.LINE_AA)
    digit, prob = classify(image)
    assert 0 <= digit <= 9
    assert 0.0 <= prob <= 1.0


def test_anomaly_decrease():
    result = detect_anomalies(
        {"value": 100, "reading_at": "2026-01-01T10:00"},
        {"value": 99, "reading_at": "2026-01-02T10:00"},
        {"growth_percent": 30, "min_interval_hours": 1, "max_interval_days": 120},
    )
    assert any(a["kind"] == "decrease" for a in result)


def test_login_locked_after_20_failures(client):
    client.post("/register", data={"username": "victim", "password": "password1"})
    for _ in range(20):
        client.post("/login", data={"username": "victim", "password": "wrong-pass"})
    response = client.post(
        "/login", data={"username": "victim", "password": "password1"}, follow_redirects=True
    )
    assert "Слишком много неудачных попыток" in response.data.decode("utf-8", "ignore")


def test_admin_can_delete_user(client):
    client.post("/register", data={"username": "admin2", "password": "password2"})
    client.post("/register", data={"username": "temp", "password": "password3"})
    con_client = client
    con_client.post("/login", data={"username": "temp", "password": "password3"})
    # make "temp" an admin? no: log in as admin2? admin2 is a normal user.
    # Use the app DB directly to find temp's id and promote admin2 to admin.
    import app as package

    con = package._connect()
    con.execute("UPDATE users SET role = 'admin' WHERE username = 'admin2'")
    temp_id = con.execute("SELECT id FROM users WHERE username = 'temp'").fetchone()["id"]
    con.commit()
    con.close()

    client.post("/logout")
    client.post("/login", data={"username": "admin2", "password": "password2"})
    response = client.post(f"/admin/users/{temp_id}/delete", follow_redirects=True)
    assert "удалён" in response.data.decode("utf-8", "ignore")
    con = package._connect()
    left = con.execute("SELECT COUNT(*) FROM users WHERE username = 'temp'").fetchone()[0]
    con.close()
    assert left == 0


def test_several_anomalies_for_one_reading_do_not_crash(client):
    _login_and_device(client)
    client.post(
        "/devices/1/readings/new",
        data={"value": "100", "reading_at": "2026-01-01T10:00"},
        follow_redirects=True,
    )
    # +100% in 30 minutes triggers both growth_spike and interval_short.
    response = client.post(
        "/devices/1/readings/new",
        data={"value": "200", "reading_at": "2026-01-01T10:30"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    page = client.get("/devices/1/history").data.decode("utf-8", "ignore")
    assert "Резкий рост" in page
    assert "короткий интервал" in page.lower()


def test_anomaly_gap():
    result = detect_anomalies(
        {"value": 100, "reading_at": "2026-01-01T10:00"},
        {"value": 110, "reading_at": "2026-06-01T10:00"},
        {"growth_percent": 30, "min_interval_hours": 1, "max_interval_days": 120},
    )
    assert any(a["kind"] == "interval_long" for a in result)


def test_same_timestamp_is_anomaly():
    result = detect_anomalies(
        {"value": 100, "reading_at": "2026-01-01T10:00"},
        {"value": 150, "reading_at": "2026-01-01T10:00"},
        {"growth_percent": 30, "min_interval_hours": 1, "max_interval_days": 120},
    )
    kinds = {a["kind"] for a in result}
    assert "interval_short" in kinds and "growth_spike" in kinds


def test_consumption_keeps_small_differences():
    from app.reports import consumption_series

    rows = [
        {"value": 0.0004, "reading_at": "2026-01-01T10:00"},
        {"value": 0.0008, "reading_at": "2026-01-02T10:00"},
    ]
    assert consumption_series(rows)[0]["consumption"] == 0.0004


def test_admin_settings_reject_non_finite(tmp_path, monkeypatch):
    from werkzeug.security import generate_password_hash

    import app as package

    monkeypatch.setattr(package, "DB_PATH", tmp_path / "admin.db")
    monkeypatch.setattr(package, "UPLOAD_DIR", tmp_path / "uploads")
    application = create_app({"TESTING": True, "SECRET_KEY": "admin-test"})
    con = package._connect()
    con.execute(
        "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
        ("boss", generate_password_hash("password1")),
    )
    con.commit()
    con.close()
    client = application.test_client()
    client.post("/login", data={"username": "boss", "password": "password1"})
    response = client.post(
        "/admin/settings",
        data={"growth_percent": "nan", "min_interval_hours": "1", "max_interval_days": "120"},
    )
    assert response.status_code == 200
    con = package._connect()
    stored = con.execute(
        "SELECT value FROM settings WHERE key = 'growth_percent'"
    ).fetchone()["value"]
    con.close()
    assert stored != "nan"


def test_mailer_validation_and_sending(monkeypatch):
    from app import mailer

    assert mailer.valid_email("user@example.ru")
    assert not mailer.valid_email("bad@")
    assert mailer.split_recipients("a@example.ru, b@example.ru; a@example.ru") == [
        "a@example.ru",
        "b@example.ru",
    ]
    assert mailer.invalid_recipients("ok@example.ru, broken") == ["broken"]

    calls = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            calls["connect"] = (host, port, timeout)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self, context=None):
            calls["starttls"] = True

        def ehlo(self):
            return None

        def login(self, user, password):
            calls["login"] = (user, password)

        def send_message(self, message, from_addr=None, to_addrs=None):
            calls["from"] = from_addr
            calls["to"] = list(to_addrs)
            calls["subject"] = message["Subject"]

        def quit(self):
            calls["quit"] = True

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    config = {
        "host": "smtp.example.ru",
        "port": 587,
        "security": "starttls",
        "user": "bot@example.ru",
        "password": "secret",
        "sender": "",
    }
    ok, message = mailer.send_email(config, ["owner@example.ru"], "Тема", "Текст")
    assert ok, message
    assert calls["connect"] == ("smtp.example.ru", 587, 10)
    assert calls["starttls"] is True
    assert calls["login"] == ("bot@example.ru", "secret")
    assert calls["to"] == ["owner@example.ru"]
    assert calls["from"] == "bot@example.ru"


def test_registration_email_and_admin_mail_settings(client, monkeypatch):
    from werkzeug.security import generate_password_hash

    import app as package
    import app.admin as admin_module

    assert client.post(
        "/register",
        data={"username": "worker2", "password": "password2", "email": "worker2@example.ru"},
    ).status_code == 302
    con = package._connect()
    email = con.execute(
        "SELECT email FROM users WHERE username = 'worker2'"
    ).fetchone()["email"]
    con.execute(
        "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
        ("boss2", generate_password_hash("password1")),
    )
    con.commit()
    con.close()
    assert email == "worker2@example.ru"

    client.post("/login", data={"username": "boss2", "password": "password1"})
    response = client.post(
        "/admin/settings",
        data={
            "growth_percent": "30",
            "min_interval_hours": "1",
            "max_interval_days": "120",
            "smtp_host": "smtp.example.ru",
            "smtp_port": "587",
            "smtp_security": "starttls",
            "smtp_user": "bot@example.ru",
            "smtp_password": "secret",
            "smtp_from": "",
            "alert_recipients": "admin@example.ru, bad-address",
        },
        follow_redirects=True,
    )
    assert "Некорректный e-mail" in response.data.decode("utf-8", "ignore")

    response = client.post(
        "/admin/settings",
        data={
            "growth_percent": "30",
            "min_interval_hours": "1",
            "max_interval_days": "120",
            "smtp_host": "smtp.example.ru",
            "smtp_port": "587",
            "smtp_security": "starttls",
            "smtp_user": "bot@example.ru",
            "smtp_password": "secret",
            "smtp_from": "",
            "alert_recipients": "admin@example.ru",
        },
        follow_redirects=True,
    )
    assert "Настройки сохранены" in response.data.decode("utf-8", "ignore")

    sent = {}

    def fake_send(config, recipients, subject, body, timeout=10):
        sent["recipients"] = list(recipients)
        sent["subject"] = subject
        sent["host"] = config["host"]
        return True, "Письмо отправлено"

    monkeypatch.setattr(admin_module, "send_email", fake_send)
    test_response = client.post("/admin/email/test", follow_redirects=True)
    assert "Письмо отправлено" in test_response.data.decode("utf-8", "ignore")
    assert sent["recipients"] == ["admin@example.ru"]
    assert sent["host"] == "smtp.example.ru"

    page = client.get("/admin/settings").data.decode("utf-8", "ignore")
    assert "пароль сохранён" in page
    assert "secret" not in page


def test_anomaly_email_goes_to_owner_and_admin_recipients(client, monkeypatch):
    import app as package
    from app import mailer

    client.post(
        "/register",
        data={"username": "owner1", "password": "password1", "email": "owner1@example.ru"},
    )
    client.post("/login", data={"username": "owner1", "password": "password1"})
    client.post(
        "/devices/new",
        data={"kind": "water", "serial": "W-1", "location": "Кухня", "digits": "6", "dials": "1"},
    )
    con = package._connect()
    con.execute("UPDATE settings SET value = 'smtp.example.ru' WHERE key = 'smtp_host'")
    con.execute(
        "UPDATE settings SET value = 'admin@example.ru' WHERE key = 'alert_recipients'"
    )
    con.commit()

    captured = {}

    def fake_send(config, recipients, subject, body, timeout=10):
        captured["recipients"] = list(recipients)
        captured["subject"] = subject
        captured["body"] = body
        return True, "ok"

    monkeypatch.setattr(mailer, "send_email", fake_send)
    ok, _ = mailer.notify_anomaly(
        con,
        1,
        [{"reading_at": "2026-01-02T10:00", "value": 200, "message": "Резкий рост"}],
        background=False,
    )
    con.close()
    assert ok
    assert captured["recipients"] == ["owner1@example.ru", "admin@example.ru"]
    assert "W-1" in captured["subject"]
    assert "Резкий рост" in captured["body"]


def test_email_validation_and_sender_display_name(client, monkeypatch):
    from werkzeug.security import generate_password_hash

    import app as package
    from app import mailer

    assert not mailer.valid_email("<meter@example.ru>")
    assert not mailer.valid_email("a@b")
    assert mailer.valid_email("user@example.ru")
    assert mailer.valid_sender("meter@example.ru")
    assert mailer.valid_sender("Счётчики.online <meter@example.ru>")
    assert not mailer.valid_sender("bad <not-an-email>")
    assert not mailer.valid_sender("Name <meter@example.ru>\nBcc: x@example.ru")

    con = package._connect()
    con.execute(
        "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
        ("boss3", generate_password_hash("password1")),
    )
    con.commit()
    con.close()
    client.post("/login", data={"username": "boss3", "password": "password1"})
    response = client.post(
        "/admin/settings",
        data={
            "growth_percent": "30",
            "min_interval_hours": "1",
            "max_interval_days": "120",
            "smtp_host": "smtp.example.ru",
            "smtp_port": "587",
            "smtp_security": "starttls",
            "smtp_user": "bot@example.ru",
            "smtp_password": "secret",
            "smtp_from": "Счётчики.online <meter@example.ru>",
            "alert_recipients": "admin@example.ru",
        },
        follow_redirects=True,
    )
    assert "Настройки сохранены" in response.data.decode("utf-8", "ignore")
    con = package._connect()
    stored = con.execute(
        "SELECT value FROM settings WHERE key = 'smtp_from'"
    ).fetchone()["value"]
    con.close()
    assert stored == "Счётчики.online <meter@example.ru>"


def test_cyrillic_serial_export_has_latin1_header(client):
    client.post("/register", data={"username": "worker3", "password": "password3"})
    client.post("/login", data={"username": "worker3", "password": "password3"})
    client.post(
        "/devices/new",
        data={
            "kind": "water",
            "serial": "Счётчик №1",
            "location": "Кухня",
            "digits": "6",
            "dials": "1",
        },
    )
    for path in ("/devices/1/export.csv", "/devices/1/export.xlsx"):
        response = client.get(path)
        assert response.status_code == 200
        disposition = response.headers["Content-Disposition"]
        disposition.encode("latin-1")  # HTTP headers must stay ASCII/latin-1
        assert all(ord(ch) < 128 for ch in disposition)
        assert "readings_" in disposition


def test_admin_report_shows_total_anomaly_count(client):
    from werkzeug.security import generate_password_hash

    import app as package

    con = package._connect()
    uid = con.execute(
        "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
        ("boss4", generate_password_hash("password1")),
    ).lastrowid
    did = con.execute(
        """INSERT INTO devices(owner_id, kind, serial, location, digits, dials)
           VALUES (?, 'water', 'W-100', 'Кухня', 6, 1)""",
        (uid,),
    ).lastrowid
    for i in range(105):
        rid = con.execute(
            """INSERT INTO readings(device_id, user_id, reading_at, value)
               VALUES (?, ?, ?, ?)""",
            (did, uid, f"2026-01-{1 + i // 24:02d}T{i % 24:02d}:00", 100 + i),
        ).lastrowid
        con.execute(
            """INSERT INTO anomalies(reading_id, kind, severity, message)
               VALUES (?, 'growth_spike', 'warning', 'Тестовая аномалия')""",
            (rid,),
        )
    con.commit()
    con.close()

    client.post("/login", data={"username": "boss4", "password": "password1"})
    page = client.get("/admin/report").data.decode("utf-8", "ignore")
    assert "Аномалий: <strong>105</strong>" in page


def test_owner_sees_notification_for_admin_entered_reading(client):
    from werkzeug.security import generate_password_hash

    import app as package

    client.post(
        "/register",
        data={"username": "owner2", "password": "password2", "email": "owner2@example.ru"},
    )
    client.post("/login", data={"username": "owner2", "password": "password2"})
    client.post(
        "/devices/new",
        data={
            "kind": "water",
            "serial": "W-77",
            "location": "Ванная",
            "digits": "6",
            "dials": "1",
        },
    )
    con = package._connect()
    con.execute(
        "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
        ("boss5", generate_password_hash("password1")),
    )
    con.commit()
    con.close()

    client.post("/logout")
    client.post("/login", data={"username": "boss5", "password": "password1"})
    client.post(
        "/devices/1/readings/new",
        data={"value": "10", "reading_at": "2026-01-01T10:00"},
        follow_redirects=True,
    )
    client.post(
        "/devices/1/readings/new",
        data={"value": "100", "reading_at": "2026-01-01T10:10"},
        follow_redirects=True,
    )
    client.post("/logout")
    client.post("/login", data={"username": "owner2", "password": "password2"})
    page = client.get("/notifications").data.decode("utf-8", "ignore")
    assert "Обнаружена аномалия" in page
    assert "W-77" in page


def test_unauthenticated_api_returns_json_401(client):
    response = client.post("/api/devices/1/recognize")
    assert response.status_code == 401
    assert response.is_json
    assert "error" in response.get_json()


def test_send_email_envelope_uses_bare_sender_address(monkeypatch):
    import smtplib

    from app import mailer

    captured = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            captured["host"] = (host, port, timeout)

        def ehlo(self):
            pass

        def starttls(self, context=None):
            captured["starttls"] = True

        def login(self, user, password):
            captured["login"] = (user, password)

        def send_message(self, message, from_addr=None, to_addrs=None):
            captured["from"] = from_addr
            captured["to"] = to_addrs
            captured["subject"] = message["Subject"]

        def quit(self):
            pass

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    ok, _status = mailer.send_email(
        {
            "host": "smtp.example.ru",
            "port": 587,
            "security": "starttls",
            "user": "bot@example.ru",
            "password": "secret",
            "sender": "Счётчики.online <meter@example.ru>",
        },
        ["owner@example.ru"],
        "Аномалия",
        "Текст",
    )
    assert ok
    assert captured["host"] == ("smtp.example.ru", 587, 10)
    assert captured["starttls"] is True
    assert captured["login"] == ("bot@example.ru", "secret")
    assert captured["from"] == "meter@example.ru"
    assert captured["to"] == ["owner@example.ru"]
    assert captured["subject"] == "Аномалия"


def test_login_next_rejects_external_and_backslash_targets(client):
    from urllib.parse import quote

    client.post("/register", data={"username": "nav", "password": "password1"})
    for target in ("//evil.example", "/\\evil.example", "https://evil.example"):
        client.post("/logout")
        response = client.post(
            f"/login?next={quote(target, safe='')}",
            data={"username": "nav", "password": "password1"},
        )
        assert response.status_code == 302
        assert response.headers["Location"] == "/"


def test_admin_actions_on_missing_user_report_error(client):
    from werkzeug.security import generate_password_hash

    import app as package

    con = package._connect()
    con.execute(
        "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
        ("boss6", generate_password_hash("password1")),
    )
    con.commit()
    con.close()
    client.post("/login", data={"username": "boss6", "password": "password1"})
    for path, data in (
        ("/admin/users/999/role", {"role": "admin"}),
        ("/admin/users/999/block", {}),
        ("/admin/users/999/reset-password", {"password": "password2"}),
    ):
        response = client.post(path, data=data, follow_redirects=True)
        page = response.data.decode("utf-8", "ignore")
        assert "Пользователь не найден." in page
