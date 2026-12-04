from voiceguard.datasets.load_generator import iter_load_calls


def test_generator_can_stream_one_hundred_thousand_valid_calls() -> None:
    generated = iter_load_calls(100_000, seed=42)
    first = next(generated)
    assert first.call_id == "load-000000000"

    count = 1
    last = first
    for call in generated:
        count += 1
        last = call

    assert count == 100_000
    assert last.call_id == "load-000099999"
