import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import { Guard } from "./ui";
import './index.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Guard><App /></Guard>
  </React.StrictMode>
)
