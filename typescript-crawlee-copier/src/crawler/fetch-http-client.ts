import { Readable } from "node:stream";

type StreamOptions = {
  url?: string | URL;
  headers?: Record<string, string | string[] | undefined>;
  method?: string;
  timeout?: { request?: number } | Record<string, number | undefined>;
  body?: BodyInit;
};

export class FetchHttpClient {
  constructor(
    private readonly userAgent: string,
    private readonly timeoutMs: number
  ) {}

  async stream(options: StreamOptions): Promise<any> {
    const url = String(options.url ?? "");
    const requestHeaders = Object.fromEntries(
      Object.entries(options.headers ?? {}).filter((entry): entry is [string, string | string[]] => entry[1] !== undefined)
    );
    const response = await fetch(url, {
      method: options.method ?? "GET",
      headers: {
        "user-agent": this.userAgent,
        accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        ...requestHeaders
      },
      body: options.body,
      redirect: "follow",
      signal: AbortSignal.timeout(options.timeout?.request ?? this.timeoutMs)
    });
    const body = Buffer.from(await response.arrayBuffer());
    const responseHeaders = Object.fromEntries([...response.headers.entries()]);
    const stream = Readable.from(body);
    return {
      stream,
      request: options,
      redirectUrls: [],
      url: response.url,
      statusCode: response.status,
      statusMessage: response.statusText,
      headers: responseHeaders,
      trailers: {},
      complete: true,
      downloadProgress: {},
      uploadProgress: {}
    };
  }

  async sendRequest<TResponseType extends string = "text">(options: StreamOptions): Promise<any> {
    const response = await this.stream(options);
    const chunks: Buffer[] = [];
    for await (const chunk of response.stream) {
      chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
    }
    return {
      ...response,
      body: Buffer.concat(chunks)
    };
  }
}
