// Everything under /trading/contrarian: one wrapper (the tabs' data, the progress line's busy report)
// around the three tab screens and the company page. Each screen renders its own kit `Page`.
import { Navigate, Route, Routes } from 'react-router-dom'
import { CandidatesPage } from './candidates'
import { CompanyPage } from './company'
import { AppFrame, ROOT } from './frame'
import { HoldingsPage } from './holdings'
import { JournalPage } from './journal'

export function ContrarianApp() {
  return (
    <AppFrame>
      <Routes>
        <Route index element={<HoldingsPage />} />
        <Route path="candidates" element={<CandidatesPage />} />
        <Route path="journal" element={<JournalPage />} />
        <Route path="company/:symbol" element={<CompanyPage />} />
        <Route path="*" element={<Navigate to={ROOT} replace />} />
      </Routes>
    </AppFrame>
  )
}

export default ContrarianApp
