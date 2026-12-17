import { Routes, Route, Navigate } from 'react-router-dom'
import { useAuthStore } from './store/authStore'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import NewProject from './pages/NewProject'
import ProjectDetail from './pages/ProjectDetail'
import CodebaseAnalysis from './pages/CodebaseAnalysis'
import TestSuite from './pages/TestSuite'
import Reports from './pages/Reports'
import Settings from './pages/Settings'
import Login from './pages/Login'
import Register from './pages/Register'
import Heal from './pages/Heal'
import Explore from './pages/Explore'
import ImportCases from './pages/ImportCases'
import VisualRegression from './pages/VisualRegression'
import RequirementsAnalysis from './pages/RequirementsAnalysis'

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { isAuthenticated } = useAuthStore()
  return isAuthenticated ? <>{children}</> : <Navigate to="/login" replace />
}

export default function App() {
  const { isAuthenticated } = useAuthStore()

  return (
    <Routes>
      <Route path="/login" element={isAuthenticated ? <Navigate to="/" replace /> : <Login />} />
      <Route path="/register" element={isAuthenticated ? <Navigate to="/" replace /> : <Register />} />
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <Layout />
          </ProtectedRoute>
        }
      >
        <Route index element={<Dashboard />} />
        <Route path="projects/new" element={<NewProject />} />
        <Route path="projects/:id" element={<ProjectDetail />} />
        <Route path="projects/:id/codebase" element={<CodebaseAnalysis />} />
        <Route path="projects/:id/heal" element={<Heal />} />
        <Route path="projects/:id/visual" element={<VisualRegression />} />
        <Route path="projects/:id/requirements" element={<RequirementsAnalysis />} />
        <Route path="projects/:id/suites/:suiteId" element={<TestSuite />} />
        <Route path="explore" element={<Explore />} />
        <Route path="import" element={<ImportCases />} />
        <Route path="reports" element={<Reports />} />
        <Route path="settings" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
