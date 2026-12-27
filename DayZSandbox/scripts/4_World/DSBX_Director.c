// Quien dirige está detrás de la cámara: mientras el estudio está conectado, infectados y animales no lo ven.
modded class PlayerBase
{
	protected bool m_DsbxOffCamera;

	void DsbxSetOffCamera(bool off)
	{
		m_DsbxOffCamera = off;
	}

	override bool CanBeTargetedByAI(EntityAI ai)
	{
		if (m_DsbxOffCamera)
		{
			return false;
		}
		return super.CanBeTargetedByAI(ai);
	}
}
