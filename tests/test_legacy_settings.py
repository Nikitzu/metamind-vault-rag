"""Settings an older metalmind install wrote under their METALMIND_ names.

metalmind bundled this engine before it was published, and its copy read
METALMIND_RECALL_REQUIRE_TOKEN and friends. A machine moving to this package
keeps those in its watcher environment, and dropping them silently would, for
one of them, switch off the recall token on a shared machine.
"""

import os
import subprocess
import sys

from metamind_vault_rag.legacy import LEGACY_NAMES, adopt_legacy_settings


def test_a_legacy_name_fills_an_unset_vault_name():
    env = {"METALMIND_RECALL_REQUIRE_TOKEN": "1"}
    adopt_legacy_settings(env)
    assert env["VAULT_RECALL_REQUIRE_TOKEN"] == "1"


def test_the_vault_name_wins_when_both_are_set():
    env = {"METALMIND_RRF_OVERFETCH": "90", "VAULT_RRF_OVERFETCH": "20"}
    adopt_legacy_settings(env)
    assert env["VAULT_RRF_OVERFETCH"] == "20"


def test_names_outside_the_list_are_left_alone():
    env = {"METALMIND_FLAVOR": "classic"}
    adopt_legacy_settings(env)
    assert env == {"METALMIND_FLAVOR": "classic"}


def test_every_setting_the_bundled_copy_read_is_covered():
    assert len(LEGACY_NAMES) == 17
    assert "RECALL_REQUIRE_TOKEN" in LEGACY_NAMES


def test_importing_the_package_enforces_a_legacy_token_setting():
    env = {k: v for k, v in os.environ.items() if not k.endswith("RECALL_REQUIRE_TOKEN")}
    env["METALMIND_RECALL_REQUIRE_TOKEN"] = "1"
    out = subprocess.run(
        [sys.executable, "-c", "from metamind_vault_rag import auth; print(auth.enforcement_enabled())"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == "True"
