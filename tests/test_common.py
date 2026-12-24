from theworker.common import canonical, ids, pii, signing


def test_signature_covers_every_byte() -> None:
    key = signing.Keypair.generate()
    sig = key.sign({"a": 1, "b": "नमस्ते"})
    assert signing.verify(key.public_key, {"b": "नमस्ते", "a": 1}, sig)
    assert not signing.verify(key.public_key, {"b": "नमस्ते", "a": 2}, sig)
    assert not signing.verify(signing.Keypair.generate().public_key, {"a": 1, "b": "नमस्ते"}, sig)
    assert not signing.verify(key.public_key, {"a": 1, "b": "नमस्ते"}, sig + "A")


def test_secret_round_trip() -> None:
    key = signing.Keypair.generate()
    assert signing.Keypair.from_secret(key.secret()).public_key == key.public_key


def test_canonical_ignores_key_order() -> None:
    assert canonical.sha256_hex({"x": 1, "y": 2}) == canonical.sha256_hex({"y": 2, "x": 1})


def test_ids_never_contain_digits() -> None:
    assert not any(c.isdigit() for _ in range(200) for c in ids.new("sk"))


def test_pii_scan() -> None:
    body = "23456789012"
    number = next(body + str(d) for d in range(10) if pii.verhoeff_ok(body + str(d)))
    spaced = f"{number[:4]} {number[4:8]} {number[8:]}"
    devanagari = number.translate(str.maketrans("0123456789", "०१२३४५६७८९"))
    assert pii.scan(f"id {number}") == ["AADHAAR_LIKE"]
    assert pii.scan(spaced) == ["AADHAAR_LIKE"]
    assert pii.scan(devanagari) == ["AADHAAR_LIKE"]
    assert pii.scan("Your OTP is 482913") == ["OTP_LIKE"]
    assert pii.scan("ओटीपी ४८२९१३") == ["OTP_LIKE"]
    assert pii.scan("Balance 184500 on 2023-06-30") == []
