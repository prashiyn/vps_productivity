"""Strip known signature promo noise from email bodies."""

from app.services.email_body_clean import body_text_for_ai, strip_noise_footers


def test_strips_vapor_footer_and_machinemaker_url():
    body = (
        "Dear team,\n\nPlease share the quote for the tank.\n\n"
        "Thanks,\nPrashanth\n\n"
        "Request you to click on below link for our latest information about VAPOR Degreasing\n"
        "https://www.themachinemaker.com/technologies/industrial-machine-cleaning-vps-technology-0512\n"
    )
    cleaned = strip_noise_footers(body)
    assert cleaned is not None
    assert "quote for the tank" in cleaned
    assert "vapor degreasing" not in cleaned.lower()
    assert "themachinemaker.com" not in cleaned.lower()
    assert "Request you to click" not in cleaned


def test_strips_case_insensitive_and_trailing_punct():
    body = (
        "Hello\n"
        "request you to click on below link for our latest information about VAPOR Degreasing.\n"
        "HTTPS://WWW.THEMACHINEMAKER.COM/technologies/industrial-machine-cleaning-vps-technology-0512?utm=1\n"
    )
    cleaned = strip_noise_footers(body) or ""
    assert "Hello" in cleaned
    assert "themachinemaker" not in cleaned.lower()
    assert "vapor degreasing" not in cleaned.lower()


def test_leaves_unrelated_content():
    body = "Please review the vapor degreasing process drawing attached."
    assert strip_noise_footers(body) == body


def test_body_text_for_ai_none():
    assert body_text_for_ai(None) is None
    assert body_text_for_ai("") == ""


def test_strips_quoted_soft_wrap_and_urldefense():
    body = (
        "Thanks\r\n"
        "> Request you to click on below link for our latest information about VAPOR\r\n"
        "> Degreasing\r\n"
        "> https://urldefense.com/v3/__https:/www.themachinemaker.com/technologies/"
        "industrial-machine-cleaning-vps-technology-0512__;!!OETW!\r\n"
    )
    cleaned = strip_noise_footers(body) or ""
    assert "Thanks" in cleaned
    assert "vapor degreasing" not in cleaned.lower()
    assert "themachinemaker" not in cleaned.lower()


def test_strips_url_split_across_quote_lines():
    body = (
        "Note\n"
        "> https://www.themachinemaker.com/technologies/industrial-machine-cleaning-vp\n"
        "> s-technology-0512\n"
    )
    cleaned = strip_noise_footers(body) or ""
    assert "Note" in cleaned
    assert "themachinemaker" not in cleaned.lower()
    assert "0512" not in cleaned


def test_strips_truncated_and_hyphen_wrapped_url():
    body = (
        "Ok\n"
        "https://www.themachinemaker.com/technologies/industrial-machine-cleaning-vps-technology-\n"
        "\n"
        "*With Best Regards*\n"
    )
    cleaned = strip_noise_footers(body) or ""
    assert "Ok" in cleaned
    assert "themachinemaker" not in cleaned.lower()
    assert "Best Regards" in cleaned

    body2 = (
        "Hi\n"
        "> https://www.themachinemaker.com/technologies/industrial-machine-cleaning-vps\n"
        "> -technology-0512\n"
    )
    cleaned2 = strip_noise_footers(body2) or ""
    assert "Hi" in cleaned2
    assert "themachinemaker" not in cleaned2.lower()
