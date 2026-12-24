// MediaPipe gira tutto in locale: i suoi file wasm vengono serviti dall'app, non da internet.
import { cpSync } from 'node:fs'
cpSync('node_modules/@mediapipe/tasks-vision/wasm', 'public/wasm', { recursive: true })
