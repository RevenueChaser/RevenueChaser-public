/** The screener boards' screen kits, by board key: the screen's half (`kit.ts`); the worker's is `boards.ts`. */
import { FUND_SCREEN } from './fundKit';
import type { ScreenKit } from './kit';

export const SCREEN_KITS: Readonly<Record<string, ScreenKit | undefined>> = { module_fundamentals: FUND_SCREEN };
