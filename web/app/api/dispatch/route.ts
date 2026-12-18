import { NextResponse } from 'next/server';

export async function POST(req: Request) {
  try {
    const body = await req.json();
    const {
      action = 'cloud',
      video_url = '',
      campaign_id = 'custom',
      max_clips = '2',
      custom_prompt = '',
      channel_handle = '@khaledusa-j2t',
    } = body;

    const token = process.env.GITHUB_PAT || process.env.GITHUB_TOKEN;
    const repo = 'whop-clipper-studio/whop-clipper';

    if (!token) {
      return NextResponse.json({ error: 'GITHUB_PAT is not set' }, { status: 500 });
    }

    let workflowFile = 'cloud_sources.yml';
    let inputs: Record<string, string> = {};

    if (action === 'cloud') {
      workflowFile = 'cloud_sources.yml';
      inputs = {
        source_url: String(video_url),
        campaign_id: String(campaign_id || 'custom'),
        max_clips: String(max_clips || '2'),
        custom_prompt: String(custom_prompt || ''),
      };
    } else if (action === 'youtube') {
      workflowFile = 'clip_pipeline.yml';
      inputs = {
        mode: 'clip',
        video_url: String(video_url),
        campaign_id: String(campaign_id || 'ymh_2b1c_december'),
        max_clips: String(max_clips || '2'),
        custom_prompt: String(custom_prompt || ''),
      };
    } else if (action === 'scout') {
      workflowFile = 'campaign_scout.yml';
      inputs = {};
    } else if (action === 'analytics') {
      workflowFile = 'analytics.yml';
      inputs = {};
    } else if (action === 'audit') {
      workflowFile = 'audit.yml';
      inputs = {
        channel_handle: String(channel_handle || '@khaledusa-j2t'),
      };
    } else {
      return NextResponse.json({ error: 'Invalid action' }, { status: 400 });
    }

    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${workflowFile}/dispatches`,
      {
        method: 'POST',
        headers: {
          Accept: 'application/vnd.github.v3+json',
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ref: 'main', inputs }),
      }
    );

    if (!res.ok) {
      const err = await res.text();
      return NextResponse.json({ error: err }, { status: res.status });
    }

    return NextResponse.json({
      success: true,
      message: `Triggered ${workflowFile} successfully! Check Telegram soon.`,
    });
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
