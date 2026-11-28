from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest

from familypoints.ai_judge import _parse_judgement, _read_photo
from familypoints.const import (
    AI_APPROVED,
    AI_DECISION_AUTONOMOUS,
    ASSIGNMENT_EVERYONE,
    ASSIGNMENT_FIRST_WINS,
    ASSIGNMENT_INDIVIDUAL,
    CLAIM_FULFILLED,
    REPEAT_DAILY,
    REPEAT_INTERVAL,
    REPEAT_ONCE,
    REPEAT_WEEKLY,
    ROLE_CHILD,
    ROLE_PARENT,
    TASK_APPROVED,
    TASK_OPEN,
    TASK_PENDING,
)
from familypoints.coordinator import FamilyPointsCoordinator
from familypoints.models import (
    AIJudgement,
    FamilyPointsData,
    LedgerEntry,
    Member,
    RepeatRule,
    Reward,
    RewardClaim,
    TaskInstance,
    TaskTemplate,
)
from familypoints.sensor import FamilyPointsBaseSensor


def make_coordinator(hass, **settings) -> FamilyPointsCoordinator:
    entry = SimpleNamespace(data=settings, options={})
    coordinator = FamilyPointsCoordinator(hass, entry)
    coordinator.model = FamilyPointsData()
    coordinator.model.members = {
        "parent": Member("parent", "Ouder", ROLE_PARENT),
        "child-a": Member("child-a", "A", ROLE_CHILD),
        "child-b": Member("child-b", "B", ROLE_CHILD),
    }
    coordinator._loaded = True
    coordinator.store = SimpleNamespace(async_save=lambda data: asyncio.sleep(0))
    return coordinator


def task(task_id="task-1", *, mode=ASSIGNMENT_FIRST_WINS, **changes) -> TaskInstance:
    values = dict(
        instance_id=task_id,
        template_id="template-1",
        titel="Kamer opruimen",
        punten=10,
        toewijzingsmodus=mode,
        toegewezen_user_ids=["child-a", "child-b"],
        aangemaakt_op="2026-11-28T10:00:00+00:00",
    )
    values.update(changes)
    return TaskInstance(**values)


def run(coro):
    return asyncio.run(coro)


class TestAuthorizationAndTaskLifecycle:
    def test_reactivate_approved_task_preserves_points_and_history(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["template-1"] = TaskTemplate(
            "template-1", "Kamer opruimen", punten=10, goedkeuring_vereist=True
        )
        coordinator.model.task_instances["task-1"] = task()
        run(coordinator.async_submit_task("task-1", "child-a"))
        run(coordinator.async_approve_task("task-1", "parent"))
        original = coordinator.model.task_instances["task-1"].to_dict()
        ledger = [entry.to_dict() for entry in coordinator.model.ledger]

        with pytest.raises(Exception, match="Alleen een ouder"):
            run(coordinator.async_reactivate_task("task-1", "child-a"))
        new_task = run(coordinator.async_reactivate_task("task-1", "parent"))
        assert new_task["instance_id"] != "task-1"
        assert new_task["status"] == TASK_OPEN
        assert new_task["template_id"] == "template-1"
        assert new_task["toegewezen_user_ids"] == ["child-a", "child-b"]
        assert new_task["afgemeld_op"] is None
        assert coordinator.model.task_instances["task-1"].to_dict() == original
        assert coordinator.model.members["child-a"].punten_saldo == 10
        assert [entry.to_dict() for entry in coordinator.model.ledger] == ledger
        with pytest.raises(Exception, match="al open"):
            run(coordinator.async_reactivate_task("task-1", "parent"))

        run(coordinator.async_submit_task(new_task["instance_id"], "child-b"))
        run(coordinator.async_approve_task(new_task["instance_id"], "parent"))
        assert coordinator.model.members["child-a"].punten_saldo == 10
        assert coordinator.model.members["child-b"].punten_saldo == 10
        assert len(coordinator.model.ledger) == 2

    def test_reactivate_rejects_nonapproved_and_missing_active_assignments(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["template-1"] = TaskTemplate(
            "template-1", "Kamer opruimen"
        )
        coordinator.model.task_instances["task-1"] = task()
        with pytest.raises(Exception, match="goedgekeurde"):
            run(coordinator.async_reactivate_task("task-1", "parent"))
        coordinator.model.task_instances["task-1"].status = TASK_APPROVED
        coordinator.model.members["child-a"].actief = False
        coordinator.model.members["child-b"].actief = False
        with pytest.raises(Exception, match="actieve"):
            run(coordinator.async_reactivate_task("task-1", "parent"))

    def test_concurrent_reactivation_creates_only_one_task(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["template-1"] = TaskTemplate(
            "template-1", "Kamer opruimen"
        )
        coordinator.model.task_instances["task-1"] = task(status=TASK_APPROVED)

        async def race():
            return await asyncio.gather(
                coordinator.async_reactivate_task("task-1", "parent"),
                coordinator.async_reactivate_task("task-1", "parent"),
                return_exceptions=True,
            )

        results = run(race())
        assert sum(not isinstance(result, Exception) for result in results) == 1
        assert sum(item.status == TASK_OPEN for item in coordinator.model.task_instances.values()) == 1

    def test_require_parent_and_active_member(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.members["parent"].actief = False
        with pytest.raises(Exception, match="geen FamilyPoints-lid"):
            coordinator.require_parent("parent")
        with pytest.raises(Exception, match="aangemelde"):
            coordinator.require_parent(None)
        coordinator.model.members["parent"].actief = True
        with pytest.raises(Exception, match="Alleen een ouder"):
            coordinator.require_parent("child-a")

    def test_child_cannot_report_someone_elses_task_or_approve(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_instances["task-1"] = task(
            toegewezen_user_ids=["child-a"]
        )
        with pytest.raises(Exception, match="niet aan dit gezinslid toegewezen"):
            run(coordinator.async_submit_task("task-1", "child-b"))
        coordinator.model.task_instances["task-1"].status = TASK_PENDING
        with pytest.raises(Exception, match="Alleen een ouder"):
            run(coordinator.async_approve_task("task-1", "child-a"))

    def test_report_approval_rejection_and_double_award_prevention(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["template-1"] = TaskTemplate(
            "template-1", "Kamer opruimen", punten=10, goedkeuring_vereist=True
        )
        coordinator.model.task_instances["task-1"] = task()

        run(coordinator.async_submit_task("task-1", "child-a"))
        assert coordinator.model.task_instances["task-1"].status == TASK_PENDING
        scheduled = []
        coordinator._schedule_optional_action = lambda *args: scheduled.append(args)
        run(coordinator.async_reject_task("task-1", "parent", "Nog stofzuigen"))
        reopened = coordinator.model.task_instances["task-1"]
        assert (reopened.status, reopened.uitgevoerd_door_user_id) == (TASK_OPEN, None)
        assert reopened.afkeur_reden == "Nog stofzuigen"
        assert scheduled[-1] == (
            "notifications",
            "async_notify_task_rejected",
            "task-1",
            "Nog stofzuigen",
            "child-a",
        )

        run(coordinator.async_submit_task("task-1", "child-a"))
        run(coordinator.async_approve_task("task-1", "parent"))
        assert coordinator.model.members["child-a"].punten_saldo == 10
        assert sum(entry.type == "taak" for entry in coordinator.model.ledger) == 1
        with pytest.raises(Exception, match="niet op goedkeuring"):
            run(coordinator.async_approve_task("task-1", "parent"))
        assert coordinator.model.members["child-a"].punten_saldo == 10

    def test_no_approval_and_autonomous_ai_award_immediately_once(self, hass):
        coordinator = make_coordinator(
            hass, ai_decision_mode=AI_DECISION_AUTONOMOUS, ai_confidence=0.85
        )
        coordinator.model.task_templates["template-1"] = TaskTemplate(
            "template-1", "Kamer", punten=7, goedkeuring_vereist=False
        )
        coordinator.model.task_instances["direct"] = task("direct", punten=7)
        run(coordinator.async_submit_task("direct", "child-a"))
        assert coordinator.model.task_instances["direct"].status == TASK_APPROVED
        assert coordinator.model.members["child-a"].punten_saldo == 7

        coordinator.model.task_templates["template-1"].goedkeuring_vereist = True
        coordinator.model.task_templates["template-1"].ai_beoordeling_actief = True
        coordinator.model.task_instances["ai"] = task("ai", punten=7)

        async def judge(item):
            return AIJudgement(AI_APPROVED, 0.9, "duidelijk klaar")

        coordinator._async_judge_task = judge
        run(coordinator.async_submit_task("ai", "child-b", "/local/familypoints/uploads/a.jpg"))
        assert coordinator.model.task_instances["ai"].status == TASK_APPROVED
        assert coordinator.model.members["child-b"].punten_saldo == 7

    def test_first_wins_submission_and_concurrent_double_claim(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["template-1"] = TaskTemplate(
            "template-1", "Gedeeld", goedkeuring_vereist=True
        )
        coordinator.model.task_instances["shared"] = task("shared")

        async def race():
            return await asyncio.gather(
                coordinator.async_submit_task("shared", "child-a"),
                coordinator.async_submit_task("shared", "child-b"),
                return_exceptions=True,
            )

        first, second = run(race())
        assert sum(not isinstance(result, Exception) for result in (first, second)) == 1
        assert coordinator.model.task_instances["shared"].uitgevoerd_door_user_id in {
            "child-a", "child-b"
        }


class TestPointsAndRewards:
    def test_penalty_floor_and_scores_are_independent_from_reward_spend(self, hass):
        coordinator = make_coordinator(hass)
        child = coordinator.model.members["child-a"]
        child.punten_saldo = 5
        child.score_week = 12
        child.score_maand = 20
        child.score_jaar = 30
        run(coordinator.async_adjust_points("child-a", -10, "straf", "parent"))
        assert (child.punten_saldo, child.score_week, child.score_maand, child.score_jaar) == (
            0, 2, 10, 20
        )

        coordinator.model.rewards["reward"] = Reward(
            "reward", "Film", kosten=0
        )
        claim = run(coordinator.async_redeem_reward("reward", "child-a"))
        scores = (child.score_week, child.score_maand, child.score_jaar)
        assert claim["kosten"] == 0
        assert (child.score_week, child.score_maand, child.score_jaar) == scores
        assert child.punten_saldo == 0

    def test_reward_is_authorized_visible_affordable_and_fulfilled_once(self, hass):
        coordinator = make_coordinator(hass)
        child = coordinator.model.members["child-a"]
        child.punten_saldo = 15
        coordinator.model.rewards["private"] = Reward(
            "private", "Alleen B", kosten=10, zichtbaar_voor_user_ids=["child-b"]
        )
        coordinator.model.rewards["movie"] = Reward("movie", "Film", kosten=10)

        with pytest.raises(Exception, match="niet beschikbaar"):
            run(coordinator.async_redeem_reward("private", "child-a"))
        claim = run(coordinator.async_redeem_reward("movie", "child-a"))
        assert child.punten_saldo == 5
        run(coordinator.async_fulfill_reward(claim["claim_id"], "parent"))
        assert coordinator.model.reward_claims[claim["claim_id"]].status == CLAIM_FULFILLED
        with pytest.raises(Exception, match="al uitgekeerd"):
            run(coordinator.async_fulfill_reward(claim["claim_id"], "parent"))
        with pytest.raises(Exception, match="Onvoldoende"):
            run(coordinator.async_redeem_reward("movie", "child-a"))


class TestGenerationAndReset:
    def test_frontend_snapshot_attributes_are_not_recorded(self):
        assert {
            "familypoints_data",
            "coordinator_data",
            "data",
            "taken",
        } <= set(FamilyPointsBaseSensor._unrecorded_attributes)

    def test_first_wins_template_automatically_assigns_all_active_children(
        self, hass
    ):
        coordinator = make_coordinator(hass)
        saved = run(
            coordinator.async_save_task_template(
                None,
                "parent",
                {
                    "titel": "Tafel afruimen",
                    "punten": 5,
                    "toewijzingsmodus": ASSIGNMENT_FIRST_WINS,
                    "toegewezen_user_ids": [],
                },
            )
        )

        assert saved["toegewezen_user_ids"] == ["parent", "child-a", "child-b"]

    @pytest.mark.parametrize(
        ("mode", "expected_groups"),
        [
            (ASSIGNMENT_EVERYONE, [["child-a"], ["child-b"]]),
            (ASSIGNMENT_FIRST_WINS, [["parent", "child-a", "child-b"]]),
        ],
    )
    def test_one_time_template_can_create_tasks_immediately(
        self, hass, mode, expected_groups
    ):
        coordinator = make_coordinator(hass)
        run(
            coordinator.async_save_task_template(
                "instant",
                "parent",
                {
                    "titel": "Nu doen",
                    "punten": 5,
                    "toewijzingsmodus": mode,
                    "toegewezen_user_ids": (
                        []
                        if mode == ASSIGNMENT_FIRST_WINS
                        else ["child-a", "child-b"]
                    ),
                    "herhaling": {"type": REPEAT_ONCE, "tijd": "23:59"},
                    "direct_aanmaken": True,
                },
            )
        )
        groups = [
            instance.toegewezen_user_ids
            for instance in coordinator.model.task_instances.values()
        ]
        assert groups == expected_groups

    def test_open_task_is_synchronized_when_template_changes(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["shared"] = TaskTemplate(
            "shared",
            "Tesg",
            toegewezen_user_ids=["child-a"],
            toewijzingsmodus=ASSIGNMENT_INDIVIDUAL,
        )
        coordinator.model.task_instances["old"] = task(
            "old",
            titel="Tesg",
            template_id="shared",
            mode=ASSIGNMENT_INDIVIDUAL,
            toegewezen_user_ids=["child-a"],
        )

        run(
            coordinator.async_save_task_template(
                "shared",
                "parent",
                {
                    "titel": "Vuilnis",
                    "punten": 5,
                    "toewijzingsmodus": ASSIGNMENT_FIRST_WINS,
                    "toegewezen_user_ids": [],
                    "herhaling": {"type": REPEAT_ONCE, "tijd": "13:00"},
                },
            )
        )

        assert len(coordinator.model.task_instances) == 1
        updated = coordinator.model.task_instances["old"]
        assert updated.titel == "Vuilnis"
        assert updated.toewijzingsmodus == ASSIGNMENT_FIRST_WINS
        assert updated.toegewezen_user_ids == ["parent", "child-a", "child-b"]

    def test_parent_can_remove_generated_task_instance(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_instances["mistake"] = task("mistake")

        with pytest.raises(Exception, match="ouder"):
            run(coordinator.async_delete_task_instance("mistake", "child-a"))
        assert "mistake" in coordinator.model.task_instances

        assert run(coordinator.async_delete_task_instance("mistake", "parent"))
        assert "mistake" not in coordinator.model.task_instances

    @pytest.mark.parametrize(
        ("mode", "expected_groups"),
        [
            (ASSIGNMENT_INDIVIDUAL, [["child-a"]]),
            (ASSIGNMENT_EVERYONE, [["child-a"], ["child-b"]]),
            (ASSIGNMENT_FIRST_WINS, [["child-a", "child-b"]]),
        ],
    )
    def test_template_assignment_rules(self, hass, mode, expected_groups):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["t"] = TaskTemplate(
            template_id="t",
            titel="Taak",
            toewijzingsmodus=mode,
            toegewezen_user_ids=["child-a", "child-b"],
            herhaling=RepeatRule(type=REPEAT_DAILY, tijd="10:00"),
        )
        now = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
        assert coordinator._generate_due_tasks(now)
        groups = [item.toegewezen_user_ids for item in coordinator.model.task_instances.values()]
        assert groups == expected_groups

    def test_repeat_rules_once_daily_weekly_interval_and_inactive_members(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.members["child-b"].actief = False
        saturday = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
        coordinator.model.task_templates = {
            "once": TaskTemplate(
                "once", "Eenmalig", toegewezen_user_ids=["child-a"],
                herhaling=RepeatRule(REPEAT_ONCE, "10:00"),
            ),
            "daily": TaskTemplate(
                "daily", "Dagelijks", toegewezen_user_ids=["child-a"],
                herhaling=RepeatRule(REPEAT_DAILY, "10:00"),
            ),
            "weekly": TaskTemplate(
                "weekly", "Wekelijks", toegewezen_user_ids=["child-a"],
                herhaling=RepeatRule(REPEAT_WEEKLY, "10:00", ["sat"]),
            ),
            "interval": TaskTemplate(
                "interval", "Interval", toegewezen_user_ids=["child-a", "child-b"],
                herhaling=RepeatRule(REPEAT_INTERVAL, "10:00", interval_dagen=3),
            ),
        }
        coordinator._generate_due_tasks(saturday)
        assert len(coordinator.model.task_instances) == 4
        coordinator._generate_due_tasks(saturday)
        assert len(coordinator.model.task_instances) == 4
        monday = saturday + timedelta(days=3)
        coordinator._generate_due_tasks(monday)
        assert sum(i.template_id == "interval" for i in coordinator.model.task_instances.values()) == 2

    def test_expiry_only_old_open_task_and_cleanup_cutoffs(self, hass):
        coordinator = make_coordinator(hass)
        coordinator.model.task_templates["t"] = TaskTemplate(
            "t", "Taak", toegewezen_user_ids=["child-a"],
            herhaling=RepeatRule(REPEAT_DAILY, "10:00", verloop_beleid="vervalt_bij_reset"),
        )
        old = task("old", status=TASK_OPEN, aangemaakt_op="2026-11-27T10:00:00+00:00")
        old.template_id = "t"
        coordinator.model.task_instances["old"] = old
        coordinator.model.task_instances["finished"] = task(
            "finished", status=TASK_APPROVED,
            aangemaakt_op="2026-09-01T00:00:00+00:00",
            beoordeeld_op="2026-09-01T00:00:00+00:00",
        )
        coordinator.model.ledger = [
            LedgerEntry("old-ledger", "2026-08-01T00:00:00+00:00"),
            LedgerEntry("new-ledger", "2026-11-01T00:00:00+00:00"),
        ]
        now = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
        coordinator._generate_due_tasks(now)
        assert old.status == "verlopen"
        assert old.beoordeeld_op == now.isoformat()
        assert len(coordinator.model.task_instances) == 3

        coordinator._run_periodic(datetime(2026, 11, 28, 3, 0, tzinfo=timezone.utc))
        assert "finished" not in coordinator.model.task_instances
        assert [entry.id for entry in coordinator.model.ledger] == ["new-ledger"]

    def test_week_month_year_resets_are_calendar_boundaries_only(self, hass):
        coordinator = make_coordinator(hass)
        for member in coordinator.model.members.values():
            member.score_week, member.score_maand, member.score_jaar = 4, 5, 6
        coordinator._run_periodic(datetime(2026, 5, 31, 23, 59, tzinfo=timezone.utc))
        assert [(m.score_week, m.score_maand, m.score_jaar) for m in coordinator.model.members.values()] == [
            (0, 0, 6)
        ] * 3
        coordinator._run_periodic(datetime(2026, 12, 31, 23, 58, tzinfo=timezone.utc))
        assert all(m.score_jaar == 6 for m in coordinator.model.members.values())
        coordinator._run_periodic(datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc))
        assert all((m.score_week, m.score_maand, m.score_jaar) == (0, 0, 0) for m in coordinator.model.members.values())


class TestAIAndUpload:
    @pytest.mark.parametrize(
        "raw",
        [
            "",
            "[]",
            '{"status":"goedgekeurd","zekerheid":0.9}',
            '{"status":"ja","zekerheid":0.9,"toelichting":"ja"}',
            '{"status":"goedgekeurd","zekerheid":true,"toelichting":"ja"}',
            '{"status":"goedgekeurd","zekerheid":1.1,"toelichting":"ja"}',
            '{"status":"goedgekeurd","zekerheid":0.9,"toelichting":" "}',
        ],
    )
    def test_ai_parser_rejects_invalid_contract(self, raw):
        with pytest.raises(ValueError):
            _parse_judgement(raw)

    def test_ai_parser_clamps_only_after_strict_validation_and_trims(self):
        result = _parse_judgement(
            '{"status":"goedgekeurd","zekerheid":1,"toelichting":"  duidelijk  "}'
        )
        assert result == AIJudgement(AI_APPROVED, 1.0, "duidelijk")

    def test_photo_reader_restricts_url_path_and_size(self, hass):
        uploads = Path(hass.config.config_dir) / "www" / "familypoints" / "uploads"
        uploads.mkdir(parents=True)
        (uploads / "ok.jpg").write_bytes(b"\xff\xd8\xffabc")
        encoded = run(_read_photo(hass, "/local/familypoints/uploads/ok.jpg"))
        assert encoded
        for unsafe in (
            "/local/familypoints/uploads/../secret.jpg",
            "/local/familypoints/uploads/.hidden.jpg",
            "/local/other/x.jpg",
        ):
            with pytest.raises(ValueError):
                run(_read_photo(hass, unsafe))

    @pytest.mark.parametrize(
        ("content_type", "data"),
        [
            ("image/jpeg", b"\xff\xd8\xffphoto"),
            ("image/png", b"\x89PNG\r\n\x1a\nrest"),
            ("image/webp", b"RIFFxxxxWEBPdata"),
        ],
    )
    def test_upload_magic_accepts_supported_formats(self, content_type, data, work_dir):
        from familypoints.upload import _save_upload

        destination = work_dir / "upload.bin"
        _save_upload(BytesIO(data), destination, content_type)
        assert destination.read_bytes() == data

    @pytest.mark.parametrize(
        ("content_type", "data", "expected"),
        [
            ("image/jpeg", b"notjpeg", "Bestandsinhoud"),
            ("image/png", b"notpngatall!", "Bestandsinhoud"),
            ("image/webp", b"RIFFxxxxNOPEdata", "Bestandsinhoud"),
            ("image/jpeg", b"", "Leeg bestand"),
        ],
    )
    def test_upload_magic_and_empty_file_rejected(
        self, content_type, data, expected, work_dir
    ):
        from familypoints.upload import _save_upload

        destination = work_dir / "upload.bin"
        with pytest.raises(Exception, match=expected):
            _save_upload(BytesIO(data), destination, content_type)
        # _save_upload deliberately has no ownership of cleanup; the HTTP view
        # removes its destination when saving raises.
        assert destination.exists()
