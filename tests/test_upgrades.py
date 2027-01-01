"""Self-contained stdlib unittest suite (zero network / zero API keys required)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent.brain import SAFETY_LOCKS
from agent.breaking_monitor import (
    can_post_breaking_today,
    compute_total_score,
    load_breaking_state,
    record_breaking_post,
)
from agent.history import TopicHistory, atomic_write_json, is_fuzzy_duplicate
from agent.repurpose import export_crosspost_pack
from agent.script_writer import (
    Scene,
    ShortScript,
    _clean_description,
    score_title_deterministically,
    select_best_hook_variant,
)
from agent.video_composer import SAFE_BOTTOM_Y, SAFE_SIDE_MARGIN, SAFE_TOP_Y, clamp_to_safe_zone
from agent.youtube_uploader import validate_publish_at


class TestUpgrades(unittest.TestCase):
    def test_safety_locks_free_only(self) -> None:
        self.assertIs(SAFETY_LOCKS["paid_apis_allowed"], False)
        self.assertEqual(SAFETY_LOCKS["max_uploads_per_24h"], 4)
        self.assertIs(SAFETY_LOCKS["copyright_strict_mode"], True)
        self.assertIs(SAFETY_LOCKS["runtime_pip_upgrade"], False)

    def test_atomic_json_write(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            payload = {"ok": True, "lang": "bn", "text": "বাংলা টেস্ট"}
            atomic_write_json(p, payload)
            loaded = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual(loaded, payload)
            # No leftover .tmp files
            self.assertEqual([x.name for x in Path(td).glob("*.tmp")], [])

    def test_duplicate_entity_and_fuzzy_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hp = Path(td) / "history.json"
            hist = TopicHistory(hp, include_run_log=False)
            hist.record(
                topic="Cristiano Ronaldo hits 20 Globe Soccer Awards in Dubai",
                topic_entity="Cristiano Ronaldo trophy awards",
                title="ক্রিষ্টিয়ানো রোনাল্ডোর মুকুটে নতুন বিশ্বরেকর্ড! #Shorts",
                video_id="CV-LPmTMyc8",
            )
            hist.record(
                topic="Hidden GTA VI Setting Revealed, Rockstar To Fix A Major Complaint",
                topic_entity="Grand Theft Auto VI",
                title="GTA VI-র এই গোপন সেটিংস জানলে চমকে যাবেন! #Shorts",
                video_id="G8hhynOqykw",
            )
            # Exact entity duplicate & 24h cooldown
            self.assertTrue(hist.is_covered("Ronaldo Dubai awards", topic_entity="Cristiano Ronaldo trophy awards"))
            self.assertTrue(hist.is_entity_on_cooldown("Grand Theft Auto VI", cooldown_hours=24))
            # Fuzzy title duplicate
            self.assertTrue(
                is_fuzzy_duplicate(
                    "ক্রিষ্টিয়ানো রোনাল্ডোর মুকুটে বিশ্বরেকর্ড! #Shorts",
                    "ক্রিষ্টিয়ানো রোনাল্ডোর মুকুটে নতুন বিশ্বরেকর্ড! #Shorts",
                )
            )
            # Distinct topic allowed
            self.assertFalse(hist.is_covered("ISRO launches new Mars weather satellite", topic_entity="ISRO Mars satellite"))
            # Same core subject (Gold) within 4 days MUST be blocked even with different wording!
            hist.record(
                topic="Gold Down From Rs 1,75,340 Record to Rs 1,27,160 Today: When Could Prices Recover in 2027? - NiftyTrader",
                topic_entity="gold bullion coins stock market index chart",
                title="সোনায় বিরাট ধস! ১ লক্ষ ৭৫ হাজার থেকে দাম নামল কোথায়? #Shorts",
                video_id="r7IFbOZGKSA",
            )
            self.assertTrue(
                hist.is_covered(
                    "Gold, silver prices on January 1, 2027: Yellow metal tops Rs 1.24 lakh - Business Today",
                    topic_entity="Gold Price India",
                )
            )

    def test_publish_at_validation(self) -> None:
        future = (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(validate_publish_at(future), future)
        self.assertIsNone(validate_publish_at(past))
        self.assertIsNone(validate_publish_at("not-a-timestamp"))
        self.assertIsNone(validate_publish_at(""))

    def test_multi_hook_scoring_winner(self) -> None:
        variants = [
            {"style": "shocking_stat", "title": "THIS SHOCKING TRUTH GONE WRONG BANG BANG #Shorts", "opening_hook": "Oh wow", "score": 99},
            {"style": "curiosity_gap", "title": "Why Ronaldo Wants 1,000 Goals Before He Retires #Shorts", "opening_hook": "Why is Ronaldo chasing 1,000 goals?", "score": 88},
            {"style": "contrast_rival", "title": "Ronaldo vs Messi: 20 Trophies Gap Explained #Shorts", "opening_hook": "Who leads the trophy race?", "score": 85},
        ]
        winner, runners = select_best_hook_variant(variants, lang="en")
        self.assertIsNotNone(winner)
        self.assertEqual(winner["style"], "curiosity_gap")
        self.assertEqual(len(runners), 2)
        self.assertGreater(
            score_title_deterministically("কেন রোনাল্ডো ২০টি ট্রফি জিতে ইতিহাস গড়লেন? #Shorts", "bn", 90),
            65,
        )

    def test_description_language_purity(self) -> None:
        en_desc = _clean_description("Big update #BanglaShorts #BanglaFacts", "en")
        self.assertNotIn("#banglashorts", en_desc.lower())
        self.assertIn("#globaltrends", en_desc.lower())
        bn_desc = _clean_description("আজকের বড় খবর", "bn")
        self.assertIn("#banglashorts", bn_desc.lower())

    def test_safe_zone_constants_and_clamp(self) -> None:
        self.assertEqual(SAFE_TOP_Y, 300)
        self.assertEqual(SAFE_BOTTOM_Y, 1500)
        self.assertEqual(SAFE_SIDE_MARGIN, 90)
        self.assertEqual(clamp_to_safe_zone(100), SAFE_TOP_Y)
        self.assertEqual(clamp_to_safe_zone(1850), SAFE_BOTTOM_Y)
        self.assertEqual(clamp_to_safe_zone(900), 900)

    def test_crosspost_pack_export(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sc = ShortScript(
                topic="ISRO Update",
                title="ISRO Launches New Mission! #Shorts",
                description="ISRO launches a historic mission today.",
                hook_headline="ISRO HISTORY!",
                pinned_comment_text="Will it succeed? YES or NO?",
                scenes=[Scene("ISRO just launched.", "ISRO rocket")],
            )
            cp = export_crosspost_pack(sc, Path(td) / "short.crosspost.txt", lang="en")
            self.assertTrue(cp.exists())
            self.assertIn("INSTAGRAM REELS", cp.read_text(encoding="utf-8"))

    def test_breaking_monitor_score_and_daily_cap(self) -> None:
        self.assertEqual(
            compute_total_score(
                {
                    "name_recognition": 10,
                    "emotion_curiosity": 9,
                    "comment_debate": 9,
                    "visual_appeal": 9,
                    "channel_fit_history": 9,
                }
            ),
            46,
        )
        # Clamp out-of-range values
        self.assertEqual(
            compute_total_score(
                {
                    "name_recognition": 15,
                    "emotion_curiosity": 10,
                    "comment_debate": 10,
                    "visual_appeal": 10,
                    "channel_fit_history": 10,
                }
            ),
            50,
        )
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st0 = load_breaking_state(d, "bn")
            self.assertTrue(can_post_breaking_today(st0, max_per_day=1))
            record_breaking_post(d, "bn", "Historic Launch", 48, "huge global event")
            st1 = load_breaking_state(d, "bn")
            self.assertFalse(can_post_breaking_today(st1, max_per_day=1))
            # Separate daily cap for Global Trends ('en')
            st_en = load_breaking_state(d, "en")
            self.assertTrue(can_post_breaking_today(st_en, max_per_day=1))


if __name__ == "__main__":
    unittest.main()
