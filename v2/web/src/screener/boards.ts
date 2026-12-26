/** The screener boards' data kits, by board key: the worker's half (`kit.ts`). The screen's half is `kits.ts`, apart so
 * that the worker loads no React. A board's kit files are imported here and there, and by no shared screener file
 * (`seam.test.ts`). */
import { AG_DATA } from './ag';
import { CHART_SETUPS_DATA } from './chartSetups';
import { FUND_DATA } from './fundSelect';
import type { DataKit } from './kit';
import { LIFECYCLE_DATA } from './lifecycle';
import { SWING_DATA } from './swing';

export const DATA_KITS: Readonly<Record<string, DataKit | undefined>> = {
  module_fundamentals: FUND_DATA,
  module_swing_potential: SWING_DATA,
  module_asymmetric_growth: AG_DATA,
  module_lifecycle: LIFECYCLE_DATA,
  module_chart_setups: CHART_SETUPS_DATA,
};
