import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { AuthProvider } from "./context/AuthContext";
import { ThemeProvider } from "./context/ThemeContext";
import { FeedbackPage } from "./pages/FeedbackPage";
import { GuestPage } from "./pages/GuestPage";
import { InvitePage } from "./pages/InvitePage";
import { LandingPage } from "./pages/LandingPage";
import { LoginPage } from "./pages/LoginPage";
import { ManageBookingPage } from "./pages/ManageBookingPage";
import { ManageTableBookingPage } from "./pages/ManageTableBookingPage";
import { ManagerPage } from "./pages/ManagerPage";
import { PlatformPage } from "./pages/PlatformPage";
import { PublicBookingPage } from "./pages/PublicBookingPage";
import { PublicHotelPage } from "./pages/PublicHotelPage";
import { PublicHotelsPage } from "./pages/PublicHotelsPage";
import { StaffPage } from "./pages/StaffPage";
import { StayLinkPage } from "./pages/StayLinkPage";

/**
 * Root application router for Tamam.
 */
export function App() {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <AuthProvider>
          <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/hotels" element={<PublicHotelsPage />} />
            <Route path="/h/:slug" element={<PublicHotelPage />} />
            <Route path="/bookings/:token" element={<PublicBookingPage />} />
            <Route path="/b/:token" element={<ManageBookingPage />} />
            <Route path="/t/:token" element={<ManageTableBookingPage />} />
            <Route path="/f/:token" element={<FeedbackPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/h/:slug/login" element={<LoginPage />} />
            <Route
              path="/platform"
              element={
                <ProtectedRoute allowedRoles={["super_admin"]}>
                  <PlatformPage />
                </ProtectedRoute>
              }
            />
            <Route path="/s/:token" element={<StayLinkPage />} />
            <Route path="/accept-invite" element={<InvitePage />} />
            <Route path="/invite/:token" element={<InvitePage />} />
            <Route
              path="/guest"
              element={
                <ProtectedRoute allowedRoles={["guest"]}>
                  <GuestPage />
                </ProtectedRoute>
              }
            />
            <Route
              path="/staff"
              element={
                <ProtectedRoute allowedRoles={["staff"]}>
                  <StaffPage />
                </ProtectedRoute>
              }
            />
            <Route
              path="/manager"
              element={
                <ProtectedRoute allowedRoles={["manager"]}>
                  <ManagerPage />
                </ProtectedRoute>
              }
            />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </AuthProvider>
      </BrowserRouter>
    </ThemeProvider>
  );
}

export default App;
