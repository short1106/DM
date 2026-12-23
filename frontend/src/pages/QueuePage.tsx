import { Link } from 'react-router-dom';
import { SortableRows } from '../components/SortableRows';
import { Empty } from '../components/Status';
import { TrackRow } from '../components/TrackRow';
import { usePlayer } from '../player/store';

export function QueuePage() {
  const queue = usePlayer((s) => s.queue);
  const current = usePlayer((s) => s.index);
  const jam = usePlayer((s) => s.jam);
  const { jumpTo, moveEntry, removeEntry, clear } = usePlayer.getState();
  return (
    <>
      <div className="mb-4 flex items-center justify-between gap-3">
        <h1 className="page-title">Warteschlange</h1>
        {jam ? (
          <Link to="/jam" className="btn">
            Jam {jam.code}
          </Link>
        ) : (
          queue.length > 0 && (
            <button type="button" className="btn" onClick={clear}>
              Leeren
            </button>
          )
        )}
      </div>
      {queue.length === 0 && (
        <Empty title="Nichts in der Warteschlange">
          Starte einen Titel über die{' '}
          <Link to="/suche" className="text-chalk underline underline-offset-4">
            Suche
          </Link>{' '}
          oder eine Playlist.
        </Empty>
      )}
      <SortableRows items={queue} idOf={(entry) => entry.key} onMove={moveEntry}>
        {(entry, index, handle) => (
          <TrackRow
            track={entry.track}
            active={index === current}
            handle={handle}
            onPlay={() => jumpTo(index)}
            onRemove={!jam || jam.can_control || jam.entries[index]?.mine ? () => removeEntry(entry.key) : undefined}
            removeLabel="Aus Warteschlange entfernen"
            note={jam?.entries[index]?.added_by ? `von ${jam.entries[index].added_by}` : undefined}
          />
        )}
      </SortableRows>
    </>
  );
}
