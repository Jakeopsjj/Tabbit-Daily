import unittest
from unittest import mock

from _loader import FakeResponse, FakeSession, load_script, sign_in_payload, status_payload


CN = load_script("tabbit_cn_tasks", "tabbit_cn_daily.py")


def account(module, number=1):
    return module.account_from_payload(
        {"name": "account-%d" % number, "token": "token-%d" % number, "uid": "user-%d" % number},
        index=number,
        default_unlock_pro=True,
        default_client_version=module.DEFAULT_CLIENT_VERSION,
    )


class TabbitTaskCenterTests(unittest.TestCase):
    def test_make_sign_in_body_supports_scene_codes(self):
        body = CN.make_sign_in_body("1.00%", scene_codes=["desktop_pet"])
        self.assertEqual(["desktop_pet"], body["scene_codes"])
        self.assertRegex(body["request_no"], r"^[0-9a-f-]{36}$")
        self.assertEqual(["daily_sign_in"], CN.make_sign_in_body("1.00%")["scene_codes"])

    def test_summarize_task_center_and_collect_bills(self):
        newbie = {
            "data": {
                "visible": True,
                "tasks": [
                    {"task_code": "chat_once", "status": "passed", "completion_event_type": "chat"},
                    {"task_code": "skill_once", "status": "available", "completion_event_type": "skill"},
                ],
                "rewards": [{"bill_id": "b1", "claimable": True, "reward_amount": 5}],
            }
        }
        invitation = {"data": {"code": "INV1", "successful_invites": 2, "total_reward": 10}}
        rewards = {
            "data": {
                "items": [
                    {"id": "b2", "claimable": True, "reward_amount": 5},
                    {"id": "b3", "claimable": False, "claimed": True, "reward_amount": 5},
                ]
            }
        }
        summary = CN.summarize_task_center(newbie, invitation, rewards)
        self.assertTrue(summary["newbie"]["visible"])
        self.assertEqual(2, len(summary["newbie"]["tasks"]))
        self.assertEqual("INV1", summary["invitation"]["code"])
        self.assertEqual(["b1", "b2"], summary["claimable_bills"])

    def test_task_center_claims_bills_with_signed_post(self):
        session = FakeSession(
            [
                FakeResponse(200, text="sign-key"),
                FakeResponse(
                    200,
                    {
                        "success": True,
                        "data": {
                            "visible": True,
                            "tasks": [
                                {"task_code": "chat_once", "status": "passed", "completion_event_type": "chat"}
                            ],
                            "rewards": [{"bill_id": "b1", "claimable": True}],
                        },
                    },
                ),
                FakeResponse(200, {"success": True, "data": {"code": "INV1", "successful_invites": 2}}),
                FakeResponse(
                    200,
                    {"success": True, "data": {"items": [{"id": "b2", "claimable": True, "reward_amount": 5}]}},
                ),
                FakeResponse(200, {"success": True}),
                FakeResponse(200, {"success": True}),
            ]
        )
        client = CN.TabbitClient(account(CN), session=session)
        summary = client.task_center()
        self.assertEqual([], summary["errors"])
        self.assertEqual(["b1", "b2"], summary["claimed_bills"])
        post_urls = [call["url"] for call in session.calls if call["method"] == "POST"]
        self.assertEqual(
            [
                CN.BASE_URL + "/api/commerce/reward/v1/bills/b1/claim",
                CN.BASE_URL + "/api/commerce/reward/v1/bills/b2/claim",
            ],
            post_urls,
        )
        for call in session.calls[4:]:
            self.assertIn("x-nonce", call["kwargs"]["headers"])
            self.assertIn("x-signature", call["kwargs"]["headers"])

    def test_process_account_enriches_desktop_pet_and_task_center(self):
        class FakeClient:
            def __init__(self, _account):
                self.claim_scenes = []
                self.closed = False
                self.claimed_daily = False

            def query_status(self):
                return {
                    "results": [
                        {"scene_code": "desktop_pet", "activity_open": True, "signed_today": False},
                        {"scene_code": "daily_sign_in", "activity_open": True, "signed_today": self.claimed_daily},
                    ]
                }

            def query_usage_percentage(self):
                return "37.50%"

            def claim(self, usage):
                self.claimed_daily = True
                return sign_in_payload("success", "reset_coupon")

            def claim_scene(self, usage, scene):
                self.claim_scenes.append((usage, scene))
                return {
                    "results": [
                        {"scene_code": scene, "sign_in_result": "success", "usage_reward_result": "pet_food"}
                    ]
                }

            def task_center(self, query_only=False):
                return {
                    "newbie": {
                        "tasks": [
                            {"task_code": "chat_once", "status": "passed"},
                            {"task_code": "skill_once", "status": "available"},
                        ]
                    },
                    "claimed_bills": ["b1"],
                    "errors": [],
                }

            def close(self):
                self.closed = True

        fake = FakeClient(None)
        with mock.patch.object(CN, "TabbitClient", lambda _: fake):
            result = CN.process_account(account(CN))
        self.assertEqual("success", result["outcome"])
        self.assertEqual([("37.50%", "desktop_pet")], fake.claim_scenes)
        self.assertIn("desktop_pet", result["extra_scenes"])
        self.assertEqual(["b1"], result["task_center"]["claimed_bills"])
        self.assertIn("桌宠签到成功", result["message"])
        self.assertIn("任务中心领奖 1 个", result["message"])
        self.assertIn("新手任务 1/2", result["message"])


if __name__ == "__main__":
    unittest.main()
