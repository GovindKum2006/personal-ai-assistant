// Backend API configuration for JARVIS PWA.
// When hosted locally via FastAPI (`uvicorn server:app`), leave DEFAULT_BACKEND_URL empty ("").
// When frontend is deployed on Vercel and backend on Render, set DEFAULT_BACKEND_URL to your Render HTTPS URL
// OR pass ?api=https://your-service.onrender.com in the browser URL or configure it in Settings.
window.JARVIS_CONFIG = {
  DEFAULT_BACKEND_URL: "https://jarvis-ai-backend-uyqa.onrender.com"
};
