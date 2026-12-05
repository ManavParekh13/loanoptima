import { describe, expect, it } from 'vitest';
import { formatCompactINR, formatMonths, formatPercent, groupByYear } from '../src/utils/format';

describe('formatters (display only)', () => {
  it('formats Indian compact currency', () => {
    expect(formatCompactINR(3840000)).toBe('₹38L');
    expect(formatCompactINR(384000)).toBe('₹3.8L');
    expect(formatCompactINR(25000000)).toBe('₹2.5Cr');
    expect(formatCompactINR(35000)).toBe('₹35K');
    expect(formatCompactINR(-35000)).toBe('-₹35K');
    expect(formatCompactINR(null)).toBe('—');
  });
  it('formats months as years + months', () => {
    expect(formatMonths(240)).toBe('20 yr');
    expect(formatMonths(155)).toBe('12 yr 11 mo');
    expect(formatMonths(7)).toBe('7 mo');
  });
  it('formats percents', () => {
    expect(formatPercent(8.5)).toBe('8.50%');
  });
  it('groups schedule rows by loan year', () => {
    const rows = Array.from({ length: 13 }, (_, i) => ({ period: i + 1, interest_component: 10, principal_component: 5, prepayment: 1 }));
    expect(groupByYear(rows)).toEqual([
      { year: 'Y1', interest: 120, principal: 72 },
      { year: 'Y2', interest: 10, principal: 6 },
    ]);
  });

  it('groups quarterly installments into loan years', () => {
    const rows = Array.from({ length: 8 }, (_, i) => ({ period: i + 1, interest_component: 10, principal_component: 5, prepayment: 0 }));
    expect(groupByYear(rows, 3)).toEqual([
      { year: 'Y1', interest: 40, principal: 20 },
      { year: 'Y2', interest: 40, principal: 20 },
    ]);
  });
});
