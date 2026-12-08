import { Link } from "react-router-dom";

import { PageHeader } from "../components/common/PageHeader";
import {
  ClipboardIcon,
  DocumentIcon,
  FolderIcon,
  HashIcon,
  LaboratoryIcon,
  TagIcon,
  UserIcon,
} from "../components/icons/AppIcons";

const cards = [
  { title: "Публикации", icon: <DocumentIcon />, to: "/admin/publications" },
  { title: "Настройки ИИ", icon: <ClipboardIcon />, to: "/admin/ai-settings" },
  { title: "Пользователи", icon: <UserIcon />, to: "/admin/users" },
  { title: "Лаборатории", icon: <LaboratoryIcon />, to: "/admin/laboratories" },
  { title: "Файлы", icon: <FolderIcon />, to: "/admin/files" },
  { title: "Авторы", icon: <UserIcon />, to: "/admin/authors" },
  { title: "Темы", icon: <TagIcon />, to: "/admin/topics" },
  { title: "Ключевые слова", icon: <HashIcon />, to: "/admin/keywords" },
  { title: "Журнал обработки", icon: <ClipboardIcon />, to: "/admin/processing-logs" },
];

export function HomePage() {
  return (
    <section className="home-page">
      <PageHeader title="Главная" description="Выберите раздел для работы" />

      <div className="home-page__grid">
        {cards.map((card) => {
          const isPublications = card.to === "/admin/publications";

          return (
            <Link
              key={card.title}
              className={`home-card${isPublications ? " home-card--primary" : ""}`}
              to={card.to}
            >
              <span className="home-card__icon">{card.icon}</span>
              <span className="home-card__content">
                <span className="home-card__title">{card.title}</span>
                {isPublications && (
                  <span className="home-card__description">
                    Каталог научных материалов: просмотр, добавление и редактирование.
                  </span>
                )}
              </span>
              {isPublications && (
                <span className="home-card__action" aria-hidden="true">
                  Открыть каталог <span>→</span>
                </span>
              )}
            </Link>
          );
        })}
      </div>
    </section>
  );
}
