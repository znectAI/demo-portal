import Box from "@mui/material/Box";
import { Outlet, Route, Routes } from "react-router-dom";
import { ScreenPlaceholder } from "./components/ScreenPlaceholder";

/**
 * The owner surfaces share a layout shell (screens.md). Login enforcement and
 * O1's real content are S-007; here it only frames the placeholder screens.
 */
function OwnerLayout(): JSX.Element {
  return (
    <Box component="main">
      <Outlet />
    </Box>
  );
}

/** The nine screens plus the `*` 404, each a placeholder until its own story. */
export default function App(): JSX.Element {
  return (
    <Routes>
      {/* Public portal (anonymous) */}
      <Route path="/" element={<ScreenPlaceholder title="Book an appointment" />} />
      <Route path="/book/details" element={<ScreenPlaceholder title="Your details" />} />
      <Route path="/book/review" element={<ScreenPlaceholder title="Check and confirm" />} />
      <Route path="/book/done" element={<ScreenPlaceholder title="You're booked" />} />
      <Route path="/privacy" element={<ScreenPlaceholder title="Privacy notice" />} />

      {/* Owner surfaces under the /owner shell (login is S-007) */}
      <Route path="/owner" element={<OwnerLayout />}>
        <Route index element={<ScreenPlaceholder title="Settings" />} />
        <Route path="login" element={<ScreenPlaceholder title="Owner login" />} />
        <Route path="privacy" element={<ScreenPlaceholder title="Privacy requests" />} />
        <Route
          path="google/callback"
          element={<ScreenPlaceholder title="Connecting Google Calendar…" />}
        />
      </Route>

      {/* Unknown path */}
      <Route path="*" element={<ScreenPlaceholder title="Not found" />} />
    </Routes>
  );
}