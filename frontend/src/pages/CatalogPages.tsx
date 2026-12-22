import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { AlbumGrid, CollectionHeader, HeaderSkeleton } from '../components/Collection';
import { Failure, RowSkeleton } from '../components/Status';
import { TrackList } from '../components/TrackRow';
import { api } from '../lib/api';
import { countTracks, totalLength } from '../lib/format';
import type { AlbumDetail, ArtistDetail } from '../lib/types';

const Loading = () => (
  <>
    <HeaderSkeleton />
    <RowSkeleton />
  </>
);

export function AlbumPage() {
  const { id = '' } = useParams();
  const { data, error, refetch } = useQuery({
    queryKey: ['album', id],
    queryFn: ({ signal }) => api.get<AlbumDetail>(`/albums/${id}`, signal),
  });
  if (error) return <Failure error={error} retry={refetch} />;
  if (!data) return <Loading />;
  return (
    <>
      <CollectionHeader title={data.name} cover={data.cover_url} tracks={data.tracks}>
        {data.artist_id ? (
          <Link to={`/interpret/${data.artist_id}`} className="text-chalk hover:text-accent">
            {data.artist}
          </Link>
        ) : (
          data.artist
        )}
        <span className="block text-sm">
          {[data.release_date.slice(0, 4), countTracks(data.tracks.length), totalLength(data.tracks)]
            .filter(Boolean)
            .join(' · ')}
        </span>
      </CollectionHeader>
      <TrackList tracks={data.tracks} />
    </>
  );
}

export function ArtistPage() {
  const { id = '' } = useParams();
  const { data, error, refetch } = useQuery({
    queryKey: ['artist', id],
    queryFn: ({ signal }) => api.get<ArtistDetail>(`/artists/${id}`, signal),
  });
  if (error) return <Failure error={error} retry={refetch} />;
  if (!data) return <Loading />;
  return (
    <>
      <CollectionHeader title={data.name} cover={data.image_url} round tracks={data.tracks}>
        Interpret
      </CollectionHeader>
      {data.tracks.length > 0 && (
        <section className="mb-8">
          <h2 className="mb-2 text-xl font-semibold">Titel</h2>
          <TrackList tracks={data.tracks} />
        </section>
      )}
      {data.albums.length > 0 && (
        <section>
          <h2 className="mb-3 text-xl font-semibold">Alben und Singles</h2>
          <AlbumGrid albums={data.albums} />
        </section>
      )}
    </>
  );
}
