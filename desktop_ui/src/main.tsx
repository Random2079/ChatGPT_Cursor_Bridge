import React from 'react';
import {createRoot} from 'react-dom/client';
import {App} from './App';
import {TransferMini} from './TransferMini';
import './style.css';
const mini=window.location.pathname.endsWith('/mini.html');
createRoot(document.getElementById('root')!).render(<React.StrictMode>{mini?<TransferMini/>:<App/>}</React.StrictMode>);
