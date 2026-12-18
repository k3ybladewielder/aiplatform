declare const process: {
  readonly env: Record<string, string | undefined>;
};

declare const Bun: {
  serve(options: {
    readonly hostname?: string;
    readonly port: number;
    readonly fetch: (req: Request) => Promise<Response> | Response;
  }): unknown;
};

interface ImportMeta {
  readonly main?: boolean;
}
