// Inside the Android app (https://localhost, no port) the backend is your Render URL.
// In a normal browser the page and API share one server, so no base is needed.
window.API_BASE = (location.hostname === 'localhost' && !location.port)
  ? 'https://flood-project-htfl.onrender.com'
  : '';
