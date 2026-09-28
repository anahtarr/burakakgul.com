import email.utils
import tempfile
from pathlib import Path

try:
    from seo_feedback import gemini_quota as quota_module
except ImportError:
    import atlas_gemini_quota as quota_module


class FakeTime:
    def __init__(self, value: float = 1_800_000_000.0) -> None:
        self.value = value

    def time(self) -> float:
        return self.value

    def sleep(self, seconds: float) -> None:
        self.value += seconds


def make_quota(tmp: str, fake: FakeTime, jitter=lambda: 0.0):
    return quota_module.GeminiQuota(
        Path(tmp) / "quota.sqlite3",
        clock=fake.time,
        sleeper=fake.sleep,
        jitter=jitter,
    )


def test_one_request_per_61_seconds() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        fake = FakeTime()
        quota = make_quota(tmp, fake)
        quota.reserve()
        quota.reserve()
        assert fake.value == 1_800_000_061.0


def test_retry_after_and_jitter_are_shared() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        fake = FakeTime()
        first = make_quota(tmp, fake, jitter=lambda: 1.0)
        second = make_quota(tmp, fake)
        first.reserve()
        retry_date = email.utils.formatdate(fake.value + 120, usegmt=True)
        delay = first.rate_limited({"Retry-After": retry_date})
        assert delay == 120.0
        second.reserve()
        assert fake.value == 1_800_000_120.0


def test_exponential_backoff_grows() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        fake = FakeTime()
        quota = make_quota(tmp, fake, jitter=lambda: 0.5)
        first = quota.rate_limited()
        fake.value += first
        second = quota.rate_limited()
        assert first == 68.625
        assert second == 137.25


if __name__ == "__main__":
    test_one_request_per_61_seconds()
    test_retry_after_and_jitter_are_shared()
    test_exponential_backoff_grows()
    print("3 Atlas quota tests passed")
