import type { Metadata, Viewport } from 'next';
import type { ReactNode } from 'react';
import './globals.css';
import { ThemeProvider } from '@/components/ThemeProvider';

export const metadata: Metadata = {
  title: {
    default: 'Lightworld AI',
    template: '%s · Lightworld AI',
  },
  description: 'Ghana-first AI workspace with grounded, cited answers.',
  applicationName: 'Lightworld AI',
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#faf8f3' },
    { media: '(prefers-color-scheme: dark)', color: '#171410' },
  ],
};

/**
 * Applies the persisted theme (localStorage "lightworld_theme", falling back
 * to the system preference) before hydration so there is no flash of the
 * wrong theme. Mirrors the logic in ThemeProvider.
 */
const themeScript = `(function(){try{var t=localStorage.getItem("lightworld_theme");var d=t==="dark"||(t!=="light"&&window.matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.classList.toggle("dark",d);}catch(e){}})();`;

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="font-sans antialiased">
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
        <ThemeProvider>{children}</ThemeProvider>
      </body>
    </html>
  );
}
