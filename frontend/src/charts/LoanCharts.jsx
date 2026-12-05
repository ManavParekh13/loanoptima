import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatCompactINR, formatDate, formatINR0, formatMonths, groupByYear } from '../utils/format';
import { AXIS, ChartCard, GRID, Legend, TICK, TooltipBox } from './ChartParts';

const PRINCIPAL = 'var(--series-principal)';
const INTEREST = 'var(--series-interest)';

/** Outstanding principal trajectory - one series, so the title names it and there is no legend box. */
export function PrincipalTrajectoryChart({ entries, installmentMonths = 1 }) {
  // x is the loan month, so yearly ticks line up whatever the installment frequency.
  const data = entries.map((e) => ({ month: e.period * installmentMonths, installment: e.period, date: e.payment_date, balance: e.closing_balance }));
  return (
    <ChartCard title="Outstanding principal" subtitle="Remaining balance after each installment">
      <ResponsiveContainer width="100%" height={260}>
        <AreaChart data={data} margin={{ top: 8, right: 12, left: 4, bottom: 0 }}>
          <defs>
            <linearGradient id="balFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={PRINCIPAL} stopOpacity={0.22} />
              <stop offset="100%" stopColor={PRINCIPAL} stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid {...GRID} />
          <XAxis dataKey="month" {...AXIS} tick={TICK} tickFormatter={(m) => (m % 12 === 0 ? `Y${m / 12}` : '')} interval={0} minTickGap={8} />
          <YAxis {...AXIS} axisLine={false} tick={TICK} tickFormatter={formatCompactINR} width={64} />
          <Tooltip
            cursor={{ stroke: 'var(--viz-axis)', strokeWidth: 1 }}
            content={
              <TooltipBox
                labelFormatter={(m, payload) => {
                  const row = payload?.[0]?.payload;
                  const which = installmentMonths === 1 ? `Month ${m}` : `Installment ${row?.installment ?? ''} (month ${m})`;
                  return `${which}${row?.date ? ` · ${formatDate(row.date)}` : ''}`;
                }}
                valueFormatter={formatINR0}
              />
            }
          />
          <Area type="monotone" dataKey="balance" name="Balance" stroke={PRINCIPAL} strokeWidth={2} fill="url(#balFill)" activeDot={{ r: 4, strokeWidth: 2, stroke: 'var(--surface-1)' }} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

/** Interest vs principal per loan year - stacked bars with a 2px surface gap between segments. */
export function InterestPrincipalChart({ entries, installmentMonths = 1 }) {
  const data = groupByYear(entries, installmentMonths);
  return (
    <ChartCard
      title="Interest vs principal by year"
      subtitle="How each year's payments split between interest and principal (incl. prepayments)"
      legend={<Legend items={[{ label: 'Principal', color: PRINCIPAL }, { label: 'Interest', color: INTEREST }]} />}
    >
      <ResponsiveContainer width="100%" height={260}>
        <BarChart data={data} margin={{ top: 8, right: 12, left: 4, bottom: 0 }} barCategoryGap="18%">
          <CartesianGrid {...GRID} />
          <XAxis dataKey="year" {...AXIS} tick={TICK} interval="preserveStartEnd" />
          <YAxis {...AXIS} axisLine={false} tick={TICK} tickFormatter={formatCompactINR} width={64} />
          <Tooltip cursor={{ fill: 'var(--viz-hover)' }} content={<TooltipBox valueFormatter={formatINR0} />} />
          <Bar dataKey="principal" name="Principal" stackId="a" fill={PRINCIPAL} stroke="var(--surface-1)" strokeWidth={1} isAnimationActive={false} />
          <Bar dataKey="interest" name="Interest" stackId="a" fill={INTEREST} stroke="var(--surface-1)" strokeWidth={1} radius={[4, 4, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

/**
 * One measure per chart (never a dual axis): total interest OR completion months.
 * Bars share one hue; the recommended/highlighted row is emphasised by the
 * stronger step plus a text label, not by color alone.
 */
export function ScenarioComparisonChart({ rows, measure, highlight }) {
  const isMonths = measure === 'months';
  const data = rows.map((r) => ({
    name: r.name,
    value: isMonths ? r.metrics.months_to_completion : r.metrics.total_interest,
    id: r.id,
  }));
  const fmt = isMonths ? formatMonths : formatCompactINR;
  return (
    <ChartCard
      title={isMonths ? 'Completion timeline' : 'Total interest'}
      subtitle={isMonths ? 'Months until the loan is fully repaid' : 'Interest paid over the remaining life of the loan'}
    >
      <ResponsiveContainer width="100%" height={Math.max(160, data.length * 40 + 30)}>
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 72, left: 8, bottom: 0 }} barCategoryGap={8}>
          <CartesianGrid {...GRID} horizontal={false} vertical />
          <XAxis type="number" {...AXIS} tick={TICK} tickFormatter={fmt} />
          <YAxis type="category" dataKey="name" {...AXIS} axisLine={false} tick={TICK} width={220} />
          <Tooltip cursor={{ fill: 'var(--viz-hover)' }} content={<TooltipBox valueFormatter={isMonths ? formatMonths : formatINR0} />} />
          <Bar dataKey="value" name={isMonths ? 'Months' : 'Total interest'} radius={[0, 4, 4, 0]} isAnimationActive={false} maxBarSize={24}>
            {data.map((d) => (
              <Cell key={d.id || d.name} fill={d.id === highlight ? 'var(--series-principal-strong)' : PRINCIPAL} />
            ))}
            <LabelList dataKey="value" position="right" formatter={fmt} className="bar-label" />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}
