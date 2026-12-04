from poms.common.common_base_test import BIG, BaseTestCase
from poms.configuration.utils import get_default_configuration_code
from poms.currencies.models import CurrencyHistory
from poms.instruments.models import Instrument, PricingPolicy
from poms.portfolios.models import PortfolioRegister
from poms.portfolios.tasks import calculate_cash_flow
from poms.transactions.models import Transaction
from poms.users.models import EcosystemDefault

AMOUNT = 1000
EUR_FX_RATE = 1.25  # EUR in the system currency (USD)


class CalculateCashFlowTest(BaseTestCase):
    databases = "__all__"

    def setUp(self):
        super().setUp()
        self.init_test_case()
        # system currency is USD; keep the cached defaults in line with this test's db
        EcosystemDefault.cache.set_cache(self.ecosystem)
        self.day = self.yesterday()
        self.portfolio = self.db_data.portfolios[BIG]
        self.instrument = self.db_data.instruments["Apple"]
        self.pricing_policy = PricingPolicy.objects.create(
            master_user=self.master_user,
            owner=self.member,
            user_code=self.random_string(),
            configuration_code=get_default_configuration_code(),
            # default_instrument_pricing_scheme=None,
            # default_currency_pricing_scheme=None,
        )
        self.portfolio_register = PortfolioRegister.objects.create(
            master_user=self.master_user,
            owner=self.member,
            portfolio=self.portfolio,
            linked_instrument=self.instrument,
            valuation_pricing_policy=self.pricing_policy,
            valuation_currency=self.db_data.usd,
        )

    def create_cash_flow(self, currency):
        _, transaction = self.db_data.cash_in_transaction(self.portfolio, amount=AMOUNT, day=self.day)
        Transaction.objects.filter(pk=transaction.pk).update(transaction_currency=currency)

    def create_fx_rate(self, currency, fx_rate):
        CurrencyHistory.objects.create(
            currency=currency,
            pricing_policy=self.pricing_policy,
            date=self.day,
            fx_rate=fx_rate,
        )

    def set_linked_instrument_currency(self, currency):
        Instrument.objects.filter(pk=self.instrument.pk).update(pricing_currency=currency)
        self.portfolio_register.linked_instrument.refresh_from_db()

    def calculate(self):
        return calculate_cash_flow(
            master_user=self.master_user,
            date=self.day,
            pricing_policy=self.pricing_policy,
            portfolio_register=self.portfolio_register,
        )

    def test__fx_ok(self):
        calculate_cash_flow(
            master_user=self.master_user,
            date=self.today(),
            pricing_policy=self.pricing_policy,
            portfolio_register=self.portfolio_register,
        )

    def test__no_system_currency_fx_transaction_in_other_currency(self):
        # linked instrument is priced in USD, there is no USD fx row on that day
        self.create_cash_flow(self.eur)
        self.create_fx_rate(self.eur, EUR_FX_RATE)

        self.assertAlmostEqual(self.calculate(), AMOUNT * EUR_FX_RATE)

    def test__no_system_currency_fx_linked_instrument_in_other_currency(self):
        # transaction is in USD, there is no USD fx row on that day
        self.set_linked_instrument_currency(self.eur)
        self.create_cash_flow(self.usd)
        self.create_fx_rate(self.eur, EUR_FX_RATE)

        self.assertAlmostEqual(self.calculate(), AMOUNT / EUR_FX_RATE)

    def test__missing_fx_of_non_system_currency_raises(self):
        self.create_cash_flow(self.eur)

        with self.assertRaises(RuntimeError):
            self.calculate()
