from datetime import date

from poms.celery_tasks.models import CeleryTask
from poms.common.factories import CurrencyFactory
from poms.currencies.models import CurrencyHistory
from poms.instruments.models import (
    CostMethod,
    ExposureCalculationModel,
    Instrument,
    LongUnderlyingExposure,
    PriceHistory,
    ShortUnderlyingExposure,
)
from poms.reports.common import Report
from poms.reports.sql_builders.balance import build
from poms.reports.tests.common_report_case import REPORT_DATE, ReportsTestCase
from poms.transactions.models import Transaction, TransactionClass

FX_TO_USD = {"EUR": 1.25, "GBP": 1.5, "USD": 1}
PRICES = {"EUR": 100, "GBP": 200, "USD": 50}
POSITION = 10
FORWARD_MULTIPLIER = 1000
CASH = {"USD": 10000 - 1000, "EUR": 400}  # Big's USD cash comes from ReportsTestCase


class BalanceExposureLocTest(ReportsTestCase):
    """
    Big also holds POSITION units of one instrument per currency, priced and exposed in that currency,
    one GBP forward whose exposure is the multiplier times the GBP rate, and EUR cash.
    USD is the system currency.
    """

    def setUp(self):
        super().setUp()
        self.gbp = CurrencyFactory(user_code="GBP", default_fx_rate=1.5)
        self.currencies = {"EUR": self.eur, "GBP": self.gbp, "USD": self.usd}
        for code in ("EUR", "GBP"):
            CurrencyHistory.objects.create(
                currency=self.currencies[code],
                pricing_policy=self.pricing_policy,
                date=REPORT_DATE,
                fx_rate=FX_TO_USD[code],
            )

        self.instruments = {}
        for code, currency in self.currencies.items():
            instrument = self.create_priced_instrument(f"Synthetic {code}", currency, PRICES[code])
            self.book(self.big, instrument, TransactionClass.BUY, POSITION, 0, 0, date(2026, 3, 2))
            self.instruments[instrument.id] = code

        self.forward = self.create_priced_instrument(
            "Synthetic GBP forward",
            self.gbp,
            1,
            exposure_calculation_model_id=ExposureCalculationModel.UNDERLYING_LONG_SHORT_EXPOSURE_NET,
            long_underlying_exposure_id=LongUnderlyingExposure.LONG_UNDERLYING_CURRENCY_FX_RATE_EXPOSURE,
            short_underlying_exposure_id=ShortUnderlyingExposure.ZERO,
            underlying_long_multiplier=FORWARD_MULTIPLIER,
        )
        self.book(self.big, self.forward, TransactionClass.BUY, 1, 0, 0, date(2026, 3, 2))

        eur_cash = self.book(self.big, None, TransactionClass.CASH_INFLOW, 0, 0, CASH["EUR"], date(2026, 3, 2))
        Transaction.objects.filter(pk=eur_cash.pk).update(transaction_currency=self.eur, settlement_currency=self.eur)

    def create_priced_instrument(self, user_code, currency, price, **fields):
        instrument = Instrument.objects.create(
            master_user=self.master_user,
            owner=self.member,
            instrument_type=self.apple.instrument_type,
            user_code=user_code,
            name=user_code,
            short_name=user_code,
            pricing_currency=currency,
            accrued_currency=currency,
            co_directional_exposure_currency=currency,
            maturity_date=date(2030, 12, 31),
            **fields,
        )
        PriceHistory.objects.create(
            instrument=instrument,
            pricing_policy=self.pricing_policy,
            date=REPORT_DATE,
            principal_price=price,
            accrued_price=0,
        )
        return instrument

    @staticmethod
    def expected(report_code):
        """Instrument currency -> (exposure in the report currency, exposure_loc in the instrument currency)"""
        result = {}
        for code, price in PRICES.items():
            local = POSITION * price
            result[code] = (round(local * FX_TO_USD[code] / FX_TO_USD[report_code], 6), local)
        return result

    @staticmethod
    def expected_forward_exposure(report_code):
        return round(FORWARD_MULTIPLIER * FX_TO_USD["GBP"] / FX_TO_USD[report_code], 6)

    @staticmethod
    def expected_cash(report_code):
        """Cash currency -> (market_value in the report currency, market_value_loc and exposure_loc as is)"""
        result = {}
        for code, amount in CASH.items():
            result[code] = (round(amount * FX_TO_USD[code] / FX_TO_USD[report_code], 6), amount, amount)
        return result

    def cash(self, items, currency_key):
        codes = {currency.id: code for code, currency in self.currencies.items()}
        totals = {}
        for item in items:
            if item["item_type"] == 2:
                code = codes[item[currency_key]]
                values = (item["market_value"], item["market_value_loc"], item["exposure_loc"])
                totals[code] = tuple(a + b for a, b in zip(totals.get(code, (0, 0, 0)), values, strict=True))
        return {code: tuple(round(value, 6) for value in values) for code, values in totals.items()}

    def exposures(self, items, instrument_key):
        result = {}
        for item in items:
            code = self.instruments.get(item.get(instrument_key))
            if code:
                result[code] = (round(item["exposure"], 6), round(item["exposure_loc"], 6))
        return result

    def forward_exposure(self, items, instrument_key):
        (item,) = [item for item in items if item.get(instrument_key) == self.forward.id]
        return round(item["exposure"], 6)

    def test_balance_report(self):
        for report_code in self.currencies:
            for calculate_pl in (False, True):
                with self.subTest(report_currency=report_code, calculate_pl=calculate_pl):
                    response = self.post_report(
                        "balance-report",
                        report_currency=self.currencies[report_code].user_code,
                        portfolios=[self.big.id],
                        calculate_pl=calculate_pl,
                    )
                    self.assertEqual(response.status_code, 200, response.content)
                    items = response.json()["items"]

                    self.assertEqual(self.exposures(items, "instrument.id"), self.expected(report_code))
                    self.assertEqual(
                        self.forward_exposure(items, "instrument.id"),
                        self.expected_forward_exposure(report_code),
                    )
                    self.assertEqual(self.cash(items, "currency.id"), self.expected_cash(report_code))

    def test_light_balance_report_task(self):
        for report_code, currency in self.currencies.items():
            with self.subTest(report_currency=report_code):
                task = CeleryTask.objects.create(
                    master_user=self.master_user,
                    member=self.member,
                    verbose_name="Balance Report",
                    type="calculate_balance_report",
                    options_object={
                        "report_date": str(REPORT_DATE),
                        "portfolios_ids": [self.big.id],
                        "accounts_ids": [],
                        "strategies1_ids": [],
                        "strategies2_ids": [],
                        "strategies3_ids": [],
                        "report_currency_id": currency.id,
                        "pricing_policy_id": self.pricing_policy.id,
                        "cost_method_id": CostMethod.AVCO,
                        "show_balance_exposure_details": False,
                        "portfolio_mode": Report.MODE_INDEPENDENT,
                        "account_mode": Report.MODE_INDEPENDENT,
                        "strategy1_mode": Report.MODE_INDEPENDENT,
                        "strategy2_mode": Report.MODE_INDEPENDENT,
                        "strategy3_mode": Report.MODE_INDEPENDENT,
                        "allocation_mode": Report.MODE_INDEPENDENT,
                    },
                )

                items = build(task_id=task.id)

                self.assertEqual(self.exposures(items, "instrument_id"), self.expected(report_code))
                self.assertEqual(
                    self.forward_exposure(items, "instrument_id"),
                    self.expected_forward_exposure(report_code),
                )
                self.assertEqual(self.cash(items, "currency_id"), self.expected_cash(report_code))
