/** The screener boards' screen kits, by board key: the screen's half (`kit.ts`); the worker's is `boards.ts`. */
import { AG_SCREEN } from './AgParts';
import { CHART_SETUPS_SCREEN } from './ChartSetupsParts';
import { FUND_SCREEN } from './fundKit';
import type { ScreenKit } from './kit';
import { LIFECYCLE_SCREEN } from './LifecycleParts';
import { SWING_SCREEN } from './SwingParts';

export const SCREEN_KITS: Readonly<Record<string, ScreenKit | undefined>> = {
  module_fundamentals: FUND_SCREEN,
  module_swing_potential: SWING_SCREEN,
  module_asymmetric_growth: AG_SCREEN,
  module_lifecycle: LIFECYCLE_SCREEN,
  module_chart_setups: CHART_SETUPS_SCREEN,
};
