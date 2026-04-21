export function Logo() {
  return (
    <div className="flex items-center">
      <span className="text-3xl font-bold tracking-tight" style={{ filter: 'drop-shadow(0 2px 4px rgba(21, 101, 192, 0.25))' }}>
        <span style={{
          background: 'linear-gradient(135deg, #0d47a1, #1565C0)',
          WebkitBackgroundClip: 'text',
          WebkitTextFillColor: 'transparent',
          backgroundClip: 'text',
        }}>Vid</span>
        <span style={{
          background: 'linear-gradient(135deg, #1976D2, #64B5F6)',
          WebkitBackgroundClip: 'text',
          WebkitTextFillColor: 'transparent',
          backgroundClip: 'text',
        }}>Search</span>
      </span>
    </div>
  );
}
