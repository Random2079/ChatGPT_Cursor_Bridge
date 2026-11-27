import React from 'react';
import {createRoot} from 'react-dom/client';
import {TransferMini} from './TransferMini';
import './mini-astra.css';

createRoot(document.getElementById('root')!).render(
 <React.StrictMode>
  <TransferMini/>
 </React.StrictMode>
);
