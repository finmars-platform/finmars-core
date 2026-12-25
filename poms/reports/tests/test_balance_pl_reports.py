import hashlib
import json
from types import SimpleNamespace

from django.test import SimpleTestCase

from poms.reports.tests.common_report_case import BACKEND_OPTIONS, PL_FIRST_DATE, ReportsTestCase
from poms.reports.utils import generate_unique_key

BIG_POSITIONS = {
    ("Big", "Big", "USD"): (9000.0, 9000.0, 0.0),
    ("Big", "Big", "Apple"): (10.0, 1200.0, 200.0),
}
SMALL_POSITIONS = {
    ("Small", "Small", "USD"): (3450.0, 3450.0, 0.0),
    ("Small", "Small", "Apple"): (5.0, 600.0, 50.0),
    ("Small", "Small", "Tesla B."): (20.0, 1200.0, 200.0),
}
MERGED_POSITIONS = {
    (None, None, "USD"): (12450.0, 12450.0, 0.0),
    (None, None, "Apple"): (15.0, 1800.0, 250.0),
    (None, None, "Tesla B."): (20.0, 1200.0, 200.0),
}


def instruments_only(positions):
    return {key: value for key, value in positions.items() if key[2] != "USD"}


class BalanceReportTest(ReportsTestCase):
    def test_independent_portfolios(self):
        response = self.post_report(
            "balance-report",
            portfolios=[self.big.id, self.small.id],
            portfolio_mode=1,
            account_mode=1,
            calculate_pl=True,
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.positions(response.json()["items"]), {**BIG_POSITIONS, **SMALL_POSITIONS})

    def test_portfolio_mode_ignore_merges_positions(self):
        response = self.post_report(
            "balance-report",
            portfolios=[self.big.id, self.small.id],
            portfolio_mode=0,
            account_mode=0,
            calculate_pl=True,
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.positions(response.json()["items"]), MERGED_POSITIONS)

    def test_portfolios_filter(self):
        response = self.post_report("balance-report", portfolios=[self.big.id], calculate_pl=True)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.positions(response.json()["items"]), BIG_POSITIONS)

    def test_portfolios_by_user_code(self):
        response = self.post_report("balance-report", portfolios=["Big", "Small"], calculate_pl=True)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.positions(response.json()["items"]), {**BIG_POSITIONS, **SMALL_POSITIONS})

    def test_no_portfolios_means_all_portfolios(self):
        response = self.post_report("balance-report", calculate_pl=True)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.positions(response.json()["items"]), {**BIG_POSITIONS, **SMALL_POSITIONS})

    def test_echoes_request(self):
        response = self.post_report("balance-report", portfolios=[self.big.id, self.small.id], portfolio_mode=0)

        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(sorted(data["portfolios"]), sorted([self.big.id, self.small.id]))
        self.assertEqual(data["portfolio_mode"], 0)

    def test_unknown_portfolio(self):
        response = self.post_report("balance-report", portfolios=["no_such_portfolio"])

        self.assertEqual(response.status_code, 400, response.content)


class PLReportTest(ReportsTestCase):
    def test_independent_portfolios(self):
        response = self.post_report(
            "pl-report",
            portfolios=[self.big.id, self.small.id],
            pl_first_date=str(PL_FIRST_DATE),
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            self.positions(response.json()["items"]),
            instruments_only({**BIG_POSITIONS, **SMALL_POSITIONS}),
        )

    def test_portfolio_mode_ignore_merges_positions(self):
        response = self.post_report(
            "pl-report",
            portfolios=[self.big.id, self.small.id],
            pl_first_date=str(PL_FIRST_DATE),
            portfolio_mode=0,
            account_mode=0,
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.positions(response.json()["items"]), instruments_only(MERGED_POSITIONS))

    def test_ytd_equals_explicit_first_date(self):
        ytd = self.post_report("pl-report", portfolios=[self.big.id, self.small.id], period_type="ytd")
        explicit = self.post_report(
            "pl-report",
            portfolios=[self.big.id, self.small.id],
            pl_first_date=str(PL_FIRST_DATE),
        )

        self.assertEqual(ytd.status_code, 200, ytd.content)
        self.assertEqual(self.positions(ytd.json()["items"]), self.positions(explicit.json()["items"]))

    def test_portfolios_filter(self):
        response = self.post_report("pl-report", portfolios=[self.small.id], pl_first_date=str(PL_FIRST_DATE))

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.positions(response.json()["items"]), instruments_only(SMALL_POSITIONS))


class BackendReportsTest(ReportsTestCase):
    def test_backend_balance_items(self):
        response = self.post_report(
            "backend-balance-report/items",
            portfolios=[self.big.id, self.small.id],
            calculate_pl=True,
            frontend_request_options=BACKEND_OPTIONS,
        )

        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data["count"], 5)
        self.assertEqual(self.positions(data["items"]), {**BIG_POSITIONS, **SMALL_POSITIONS})

    def test_backend_pl_items(self):
        response = self.post_report(
            "backend-pl-report/items",
            portfolios=[self.big.id, self.small.id],
            pl_first_date=str(PL_FIRST_DATE),
            frontend_request_options=BACKEND_OPTIONS,
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            self.positions(response.json()["items"]),
            instruments_only({**BIG_POSITIONS, **SMALL_POSITIONS}),
        )

    def test_backend_pl_items_cached(self):
        kwargs = dict(
            portfolios=[self.big.id],
            pl_first_date=str(PL_FIRST_DATE),
            frontend_request_options=BACKEND_OPTIONS,
        )
        first = self.post_report("backend-pl-report/items", **kwargs)
        second = self.post_report("backend-pl-report/items", **kwargs)

        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(first.json()["report_instance_id"], second.json()["report_instance_id"])
        self.assertEqual(self.positions(second.json()["items"]), instruments_only(BIG_POSITIONS))


class TransactionReportTest(ReportsTestCase):
    def test_bundle(self):
        # PortfolioRegister.save() creates a bundle with the register's user_code
        url = f"/{self.realm_code}/{self.space_code}/api/v1/reports/transaction-report/"
        response = self.client.post(
            path=url,
            format="json",
            data={"begin_date": "2025-01-01", "end_date": "2026-09-30", "bundle": "Small"},
        )

        self.assertEqual(response.status_code, 200, response.content)
        portfolios = {item["portfolio.id"] for item in response.json()["items"]}
        self.assertEqual(portfolios, {self.small.id})


class GenerateUniqueKeyTest(SimpleTestCase):
    def make_instance(self, portfolios):
        named = lambda user_code: SimpleNamespace(user_code=user_code)  # noqa: E731
        return SimpleNamespace(
            report_date="2026-09-30",
            pl_first_date="2025-12-31",
            report_currency=named("USD"),
            cost_method=named("avco"),
            pricing_policy=named("pp"),
            portfolio_mode=1,
            account_mode=1,
            strategy1_mode=1,
            strategy2_mode=1,
            strategy3_mode=1,
            allocation_mode=0,
            calculate_pl=False,
            portfolios=[named(user_code) for user_code in portfolios],
            accounts=[],
            strategies1=[],
            strategies2=[],
            strategies3=[],
            custom_fields_to_calculate="",
        )

    def test_key_is_stable(self):
        # Pinned: PLReportInstance rows are looked up by this key, a format change invalidates them
        expected_settings = json.dumps(
            {
                "account_mode": 1,
                "accounts": [],
                "allocation_mode": 0,
                "calculate_pl": False,
                "cost_method": "avco",
                "custom_fields_to_calculate": "",
                "pl_first_date": "2025-12-31",
                "portfolio_mode": 1,
                "portfolios": ["Big", "Small"],
                "pricing_policy": "pp",
                "report_currency": "USD",
                "report_date": "2026-09-30",
                "report_type": "pnl",
                "strategies1": [],
                "strategies2": [],
                "strategies3": [],
                "strategy1_mode": 1,
                "strategy2_mode": 1,
                "strategy3_mode": 1,
            },
            sort_keys=True,
        )

        settings, unique_key = generate_unique_key(self.make_instance(["Small", "Big"]), "pnl")

        self.assertEqual(settings, expected_settings)
        self.assertEqual(unique_key, hashlib.md5(expected_settings.encode()).hexdigest())

    def test_key_depends_on_portfolios(self):
        _, both = generate_unique_key(self.make_instance(["Big", "Small"]), "pnl")
        _, one = generate_unique_key(self.make_instance(["Big"]), "pnl")

        self.assertNotEqual(both, one)
