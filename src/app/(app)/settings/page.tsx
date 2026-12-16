export default function SettingsPage() {
  return (
    <main className="flex flex-col gap-4 p-6">
      <h1 className="text-xl">Impostazioni — TODO</h1>
      <form action="/auth/signout" method="post">
        <button className="rounded-full border border-white/20 px-4 py-2 text-sm">Esci</button>
      </form>
    </main>
  );
}
