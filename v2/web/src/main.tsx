import { createRoot } from 'react-dom/client';

import { App } from './App';
import { JobsProvider } from './components/jobs';
import { loadMarks } from './components/marks';
import { applyStoredDensity } from './theme/density';
import { applyStoredTheme, followTheme } from './theme/theme';
import './theme/tokens.css';
import './theme/fonts.css';
import './app.css';
import './components/components.css';

applyStoredTheme();
followTheme();
applyStoredDensity();
void loadMarks();

const host = document.getElementById('root');
if (!host) throw new Error('#root is missing from index.html');
createRoot(host).render(<JobsProvider><App /></JobsProvider>);
