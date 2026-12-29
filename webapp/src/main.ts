import { mount } from 'svelte'
import './app.css'
import App from './App.svelte'
import { watchImages } from './lib/images'

watchImages()

mount(App, { target: document.getElementById('app')! })
