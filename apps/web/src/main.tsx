import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { Studio } from './parted/Studio';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Studio />
  </StrictMode>,
);
