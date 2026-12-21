import datetime
from types import SimpleNamespace

from django.test import SimpleTestCase

from poms.common.formula_accruals import calculate_accrual_schedule_factor, get_coupon
from poms.instruments.models import AccrualCalculationModel, Periodicity


def _isda_model():
    return AccrualCalculationModel(id=AccrualCalculationModel.DAY_COUNT_ACT_ACT_ISDA)


def _semi_annual():
    return Periodicity(id=Periodicity.SEMI_ANNUALLY)


class TestActActIsdaScheduleFactor(SimpleTestCase):
    def _factor(self, start, first_coupon, price_date):
        return calculate_accrual_schedule_factor(
            accrual_calculation_model=_isda_model(),
            periodicity=_semi_annual(),
            dt1=start,
            dt2=price_date,
            dt3=first_coupon,
            maturity_date=datetime.date(2030, 1, 1),
        )

    def test_crosses_into_leap_year(self):
        factor = self._factor(datetime.date(2023, 10, 1), datetime.date(2024, 4, 1), datetime.date(2024, 2, 1))
        self.assertAlmostEqual(factor, 92 / 365 + 31 / 366)

    def test_crosses_out_of_leap_year(self):
        factor = self._factor(datetime.date(2024, 10, 1), datetime.date(2025, 4, 1), datetime.date(2025, 2, 1))
        self.assertAlmostEqual(factor, 92 / 366 + 31 / 365)

    def test_inside_leap_year(self):
        factor = self._factor(datetime.date(2024, 1, 15), datetime.date(2024, 7, 15), datetime.date(2024, 6, 1))
        self.assertAlmostEqual(factor, 138 / 366)

    def test_no_leap_year(self):
        factor = self._factor(datetime.date(2022, 3, 1), datetime.date(2022, 9, 1), datetime.date(2022, 8, 1))
        self.assertAlmostEqual(factor, 153 / 365)


class TestActActIsdaCoupon(SimpleTestCase):
    def _coupon(self, size, start, end):
        accrual = SimpleNamespace(
            accrual_calculation_model=_isda_model(),
            accrual_size=size,
            periodicity=_semi_annual(),
        )
        return get_coupon(accrual, start, end)

    def test_isda_example_crosses_into_leap_year(self):
        # 1 Nov 2003 to 1 May 2004: 61 days in 2003 and 121 days in 2004
        coupon = self._coupon(1.0, datetime.date(2003, 11, 1), datetime.date(2004, 5, 1))
        self.assertAlmostEqual(coupon, 61 / 365 + 121 / 366)

    def test_period_ending_on_first_day_of_leap_year(self):
        coupon = self._coupon(5.0, datetime.date(2023, 7, 1), datetime.date(2024, 1, 1))
        self.assertAlmostEqual(coupon, 5.0 * 184 / 365)

    def test_crosses_out_of_leap_year(self):
        coupon = self._coupon(5.0, datetime.date(2024, 7, 1), datetime.date(2025, 1, 1))
        self.assertAlmostEqual(coupon, 5.0 * 184 / 366)

    def test_inside_leap_year(self):
        coupon = self._coupon(5.0, datetime.date(2024, 1, 1), datetime.date(2024, 7, 1))
        self.assertAlmostEqual(coupon, 5.0 * 182 / 366)
