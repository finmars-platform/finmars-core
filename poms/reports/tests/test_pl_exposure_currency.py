from datetime import date

from poms.common.common_base_test import BIG, SMALL
from poms.currencies.models import CurrencyHistory
from poms.instruments.models import Instrument, PriceHistory
from poms.portfolios.models import PortfolioBundle, PortfolioRegister
from poms.reports.tests.common_report_case import PL_FIRST_DATE, REPORT_DATE, ReportsTestCase
from poms.transactions.models import TransactionClass


class PLExposureCurrencyTest(ReportsTestCase):
    """
    Big also holds a USD-priced instrument exposed to EUR and Small an EUR-priced one,
    so in Big's own report EUR is referenced only as an exposure currency.
    """

    def setUp(self):
        super().setUp()
        for day in (PL_FIRST_DATE, REPORT_DATE):
            CurrencyHistory.objects.create(
                currency=self.eur, pricing_policy=self.pricing_policy, date=day, fx_rate=1.2
            )
        self.eur_exposed = self.create_priced_instrument("Synthetic EUR exposed", self.usd, self.eur)
        self.eur_priced = self.create_priced_instrument("Synthetic EUR priced", self.eur, self.eur)
        self.book(self.big, self.eur_exposed, TransactionClass.BUY, 4, -400, -400, date(2026, 3, 2))
        self.book(self.small, self.eur_priced, TransactionClass.BUY, 2, -200, -200, date(2026, 3, 2))

        self.bundle = PortfolioBundle.objects.create(
            master_user=self.master_user,
            owner=self.member,
            user_code="synthetic-bundle",
            name="Synthetic bundle",
        )
        self.bundle.registers.set(
            PortfolioRegister.objects.filter(master_user=self.master_user, user_code__in=[BIG, SMALL])
        )

    def create_priced_instrument(self, user_code, pricing_currency, exposure_currency):
        instrument = Instrument.objects.create(
            master_user=self.master_user,
            owner=self.member,
            instrument_type=self.apple.instrument_type,
            user_code=user_code,
            name=user_code,
            short_name=user_code,
            pricing_currency=pricing_currency,
            accrued_currency=pricing_currency,
            co_directional_exposure_currency=exposure_currency,
            maturity_date=date(2030, 12, 31),
        )
        for day, price in ((PL_FIRST_DATE, 100), (REPORT_DATE, 110)):
            PriceHistory.objects.create(
                instrument=instrument,
                pricing_policy=self.pricing_policy,
                date=day,
                principal_price=price,
                accrued_price=0,
            )
        return instrument

    def big_rows(self, **selection):
        response = self.post_report("pl-report", pl_first_date=str(PL_FIRST_DATE), **selection)
        self.assertEqual(response.status_code, 200, response.content)
        return {item["id"]: item for item in response.json()["items"] if item.get("portfolio.id") == self.big.id}

    def test_portfolio_rows_do_not_depend_on_other_portfolios(self):
        alone = self.big_rows(portfolios=[self.big.id])

        for selection in ({"portfolios": [self.big.id, self.small.id]}, {"bundle": self.bundle.id}):
            with self.subTest(**selection):
                self.assertEqual(self.big_rows(**selection), alone)

        (exposed_row,) = [row for row in alone.values() if row.get("instrument.id") == self.eur_exposed.id]
        self.assertEqual(exposed_row.get("exposure_currency.id"), self.eur.id)
