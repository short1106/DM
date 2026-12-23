import type { ReactNode } from 'react';
import { errorMessage } from '../lib/api';
import { useToasts } from '../lib/toast';

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="max-w-md py-10">
      <h2 className="text-xl font-semibold">{title}</h2>
      {children && <div className="mt-2 text-mist">{children}</div>}
    </div>
  );
}

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div role="alert" className="max-w-md py-10">
      <p className="text-alert">{errorMessage(error)}</p>
      {retry && (
        <button type="button" className="btn mt-4" onClick={retry}>
          Erneut versuchen
        </button>
      )}
    </div>
  );
}

export function RowSkeleton({ rows = 8 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Wird geladen">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex items-center gap-3 px-2 py-2">
          <div className="skeleton h-11 w-11" />
          <div className="flex-1 space-y-2">
            <div className="skeleton h-4 w-2/5" />
            <div className="skeleton h-3 w-1/4" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function CardSkeleton({ cards = 10 }: { cards?: number }) {
  return (
    <div role="status" aria-label="Wird geladen" className="card-grid">
      {Array.from({ length: cards }, (_, index) => (
        <div key={index} className="space-y-2">
          <div className="skeleton aspect-square w-full" />
          <div className="skeleton h-4 w-3/4" />
        </div>
      ))}
    </div>
  );
}

export function Toasts() {
  const toasts = useToasts((s) => s.toasts);
  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed inset-x-3 bottom-52 z-50 flex flex-col items-center gap-2 md:bottom-36 lg:bottom-6"
    >
      {toasts.map((toast) => (
        <p
          key={toast.id}
          className={`pop-in max-w-md rounded-lg border bg-raised px-4 py-2 text-sm shadow-lg ${
            toast.tone === 'error' ? 'border-alert text-alert' : 'border-line'
          }`}
        >
          {toast.text}
        </p>
      ))}
    </div>
  );
}
