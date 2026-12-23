/** The screener boards' data kits, by board key: the worker's half (`kit.ts`). The screen's half is `kits.ts`, apart so
 * that the worker loads no React. A board's kit files are imported here and there, and by no shared screener file
 * (`seam.test.ts`). */
import { FUND_DATA } from './fundSelect';
import type { DataKit } from './kit';

export const DATA_KITS: Readonly<Record<string, DataKit | undefined>> = { module_fundamentals: FUND_DATA };
