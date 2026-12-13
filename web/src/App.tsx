import Box from "@mui/material/Box";
import { Outlet, Route, Routes } from "react-router-dom";
import { RequireAuth } from "./components/RequireAuth";
import { ScreenPlaceholder } from "./components/ScreenPlaceholder";
import { BookingConfirmation } from "./screens/BookingConfirmation";
import { BookingDetails } from "./screens/BookingDetails";
import { GoogleCallback } from "./screens/GoogleCallback";
import { OwnerLogin } from "./screens/OwnerLogin";
import { OwnerSettings } from "./screens/OwnerSettings";
import { PrivacyNotice } from "./screens/PrivacyNotice";
import { PrivacyRequests } from "./screens/PrivacyRequests";
import { Review } from "./screens/Review";
import { SlotList } from "./screens/SlotList";

/**
 * The owner surfaces share a layout shell (screens.md). The O1 login screen is
 * public; the rest of `/owner` sits behind the auth guard (S-007).
 */
function OwnerLayout(): JSX.Element {
  return (
    <Box component="main">
      <Outlet />
    </Box>
  );
}

/** The nine screens plus the `*` 404; the owner surfaces are login-protected. */
export default function App(): JSX.Element {
  return (
    <Routes>
      {/* Public portal (anonymous) */}
      <Route path="/" element={<SlotList />} />
      <Route path="/book/details" element={<BookingDetails />} />
      <Route path="/book/review" element={<Review />} />
      <Route path="/book/done" element={<BookingConfirmation />} />
      <Route path="/privacy" element={<PrivacyNotice />} />

      {/* The O1 login screen is public; it grants entry to the guarded owner surfaces. */}
      <Route path="/owner/login" element={<OwnerLogin />} />

      {/* Owner surfaces behind the auth guard (P-ADR-009). */}
      <Route path="/owner" element={<RequireAuth><OwnerLayout /></RequireAuth>}>
        <Route index element={<OwnerSettings />} />
        <Route path="privacy" element={<PrivacyRequests />} />
        <Route path="google/callback" element={<GoogleCallback />} />
      </Route>

      {/* Unknown path */}
      <Route path="*" element={<ScreenPlaceholder title="Not found" />} />
    </Routes>
  );
}