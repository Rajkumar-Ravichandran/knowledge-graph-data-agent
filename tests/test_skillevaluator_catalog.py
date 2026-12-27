from eval.skillevaluator_catalog import assert_catalog_matches_disk, discover_skill_ids


def test_catalog_matches_disk() -> None:
    assert_catalog_matches_disk()
    assert len(discover_skill_ids()) == 25
