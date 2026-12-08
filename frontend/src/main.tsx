import React from "react";
import ReactDOM from "react-dom/client";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router-dom";

import { AppLayout } from "./components/layout/AppLayout";
import { ReaderLayout } from "./components/layout/ReaderLayout";
import { RequireAuth } from "./components/auth/RequireAuth";
import { AuthProvider } from "./context/AuthContext";
import { LoginPage } from "./pages/LoginPage";
import { AiSettingsPage } from "./pages/AiSettingsPage";
import { UsersPage } from "./pages/UsersPage";
import { UserEditPage } from "./pages/UserEditPage";
import { ProfilePage } from "./pages/ProfilePage";
import { MyPublicationsPage } from "./pages/MyPublicationsPage";

import { AuthorsPage } from "./pages/AuthorsPage";
import { FilesPage } from "./pages/FilesPage";
import { HomePage } from "./pages/HomePage";
import { KeywordsPage } from "./pages/KeywordsPage";
import { LaboratoriesPage } from "./pages/LaboratoriesPage";
import { ProcessingLogsPage } from "./pages/ProcessingLogsPage";
import { PublicationBulkImportPage } from "./pages/PublicationBulkImportPage";
import { PublicationCreatePage } from "./pages/PublicationCreatePage";
import { PublicationDetailsPage } from "./pages/PublicationDetailsPage";
import { PublicationEditPage } from "./pages/PublicationEditPage";
import { PublicationsPage } from "./pages/PublicationsPage";
import { TopicsPage } from "./pages/TopicsPage";

import { ReaderAssistantPage } from "./pages/reader/ReaderAssistantPage";
import { ReaderHomePage } from "./pages/reader/ReaderHomePage";
import { ReaderPublicationDetailsPage } from "./pages/reader/ReaderPublicationDetailsPage";
import { ReaderPublicationsPage } from "./pages/reader/ReaderPublicationsPage";
import { ReaderSemanticSearchPage } from "./pages/reader/ReaderSemanticSearchPage";

import "./scss/main.scss";

const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    path: "/",
    element: <RequireAuth><ReaderLayout /></RequireAuth>,
    children: [
      { index: true, element: <ReaderHomePage /> },
      { path: "profile", element: <ProfilePage /> },
      { path: "my-publications", element: <MyPublicationsPage /> },
      { path: "laboratories", element: <LaboratoriesPage readOnly /> },
      { path: "publications", element: <ReaderPublicationsPage /> },
      {
        path: "publications/:publicationId",
        element: <ReaderPublicationDetailsPage />,
      },
      { path: "semantic-search", element: <ReaderSemanticSearchPage /> },
      { path: "assistant", element: <ReaderAssistantPage /> },
      { path: "ai-settings", element: <RequireAuth curator><Navigate to="/admin/ai-settings" replace /></RequireAuth> },
    ],
  },

  {
    path: "/admin",
    element: <RequireAuth curator><AppLayout /></RequireAuth>,
    children: [
      { index: true, element: <HomePage /> },
      { path: "ai-settings", element: <AiSettingsPage /> },
      { path: "users", element: <UsersPage /> },
      { path: "users/:userId/edit", element: <UserEditPage /> },
      { path: "laboratories", element: <LaboratoriesPage /> },

      { path: "publications", element: <PublicationsPage /> },
      { path: "publications/new", element: <PublicationCreatePage /> },
      { path: "publications/import", element: <PublicationBulkImportPage /> },

      {
        path: "publications/:publicationId/edit",
        element: <PublicationEditPage />,
      },

      {
        path: "publications/:publicationId",
        element: <PublicationDetailsPage />,
      },

      { path: "files", element: <FilesPage /> },
      { path: "authors", element: <AuthorsPage /> },
      { path: "topics", element: <TopicsPage /> },
      { path: "keywords", element: <KeywordsPage /> },
      { path: "processing-logs", element: <ProcessingLogsPage /> },
    ],
  },
]);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AuthProvider><RouterProvider router={router} /></AuthProvider>
  </React.StrictMode>,
);
