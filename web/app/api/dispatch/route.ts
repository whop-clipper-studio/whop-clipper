import { NextResponse } from 'next/server';

export async function POST(req: Request) {
  try {
    const { video_url, campaign_id, mode = 'clip' } = await req.json();

    const token = process.env.GITHUB_PAT || process.env.GITHUB_TOKEN;
    const repo = 'whop-clipper-studio/whop-clipper';

    if (!token) {
      return NextResponse.json({ error: 'GITHUB_PAT is not set' }, { status: 500 });
    }

    const res = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/clip_pipeline.yml/dispatches`, {
      method: 'POST',
      headers: {
        'Accept': 'application/vnd.github.v3+json',
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        ref: 'main',
        inputs: {
          mode: mode,
          video_url: video_url || '',
          campaign_id: campaign_id || 'ymh_2b1c_december',
        },
      }),
    });

    if (!res.ok) {
      const err = await res.text();
      return NextResponse.json({ error: err }, { status: res.status });
    }

    return NextResponse.json({ success: true, message: 'Workflow dispatched successfully!' });
  } catch (error: any) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }
}
