import { use } from "react";

interface ParamHeadingProps<T> {
  params: Promise<T>;
  title: (params: T) => string;
}

/** Page title that comes from the route params. Render it inside `<Suspense>`: params are only known per request. */
export function ParamHeading<T>({ params, title }: ParamHeadingProps<T>) {
  return <h1 className="text-2xl font-semibold tracking-tight">{title(use(params))}</h1>;
}
